#!/usr/bin/env python3
"""Stage B of the Jira ticket bot: post drafted comments, deterministically.

Stage A (an LLM) writes drafts/tickets/<EPIC>.json with progress notes and closure
proposals. This script validates the draft against the real epic tree, then writes to
Jira. No AI. Standard library plus requests.

Safety boundary: the scope is the epic plus its descendants (tickets.MAX_DEPTH levels),
fetched live from Jira. A draft entry for any key outside that scope is rejected and
never written. The bot never closes a ticket on its own judgment: a human adds
APPROVE_LABEL, and the approval sweep (which runs first) does the transition.

Per epic, in order:
  1. build scope
  2. approval sweep (independent of the draft)
  3. validate the draft
  4. progress comments
  5. closure proposals

  python3 execution/post_ticket_updates.py [--epic MED-408] [--dry-run] [--drafts-dir drafts/tickets]
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
import time
from dataclasses import dataclass, field
from typing import Any

import requests

from tickets import (
    APPROVE_LABEL,
    BOT_TAG,
    MAX_COMMENT_CHARS,
    MAX_DEPTH,
    MAX_REASON_CHARS,
    PROPOSED_LABEL,
    REPOST_COOLDOWN_HOURS,
    WATCHED_EPICS,
)

TIMEOUT = 30
MAX_429_RETRIES = 4
MAX_RETRY_WAIT_S = 120
SEARCH_FIELDS = "summary,status,labels"
PARENT_BATCH = 50
DASH_CHARS = (chr(0x2014), chr(0x2013))  # em-dash, en-dash: banned in anything we post


class JiraError(Exception):
    """A failed Jira call. Carries enough text to log."""


# ------------------------------------------------------------------------ pure logic


def has_dash(text: str) -> bool:
    """True if text contains an em-dash or an en-dash."""
    return any(d in (text or "") for d in DASH_CHARS)


def browse_url(site: str, key: str) -> str:
    return f"https://{site}/browse/{key}"


def status_category(issue_fields: dict[str, Any]) -> str:
    """Status category key ("new", "indeterminate", "done") of an issue's fields."""
    status = (issue_fields or {}).get("status") or {}
    return ((status.get("statusCategory") or {}).get("key")) or ""


def _is_http_url(s: Any) -> bool:
    return isinstance(s, str) and re.match(r"^https?://\S+$", s) is not None


def validate_draft(draft: dict[str, Any], scope: dict[str, Any]) -> tuple[dict[str, list], list[dict[str, str]]]:
    """Split a draft into accepted and rejected entries. Pure: no network.

    `scope` is any mapping keyed by issue key (the epic tree). Returns
    (accepted, rejected) where accepted = {"updates": [...], "close_proposals": [...]}
    and rejected = [{"kind", "key", "reason"}]. One bad entry never blocks the others.
    """
    accepted: dict[str, list] = {"updates": [], "close_proposals": []}
    rejected: list[dict[str, str]] = []

    def reject(kind: str, entry: Any, why: str) -> None:
        key = entry.get("key") if isinstance(entry, dict) else None
        rejected.append({"kind": kind, "key": str(key) if key else "?", "reason": why})

    def common_checks(kind: str, entry: Any, text_field: str, limit: int, links_field: str) -> str | None:
        if not isinstance(entry, dict):
            return "entry is not an object"
        key = entry.get("key")
        if not isinstance(key, str) or not key:
            return "missing key"
        if key not in scope:
            return f"{key} is outside the epic tree"
        text = entry.get(text_field)
        if not isinstance(text, str) or not text.strip():
            return f"{text_field} is empty"
        if len(text) > limit:
            return f"{text_field} is {len(text)} chars, max {limit}"
        if has_dash(text):
            return f"{text_field} contains an em-dash or en-dash"
        links = entry.get(links_field, [])
        if links is None:
            links = []
        if not isinstance(links, list) or not all(_is_http_url(u) for u in links):
            return f"{links_field} must be a list of http(s) URLs"
        if any(has_dash(u) for u in links):
            return f"{links_field} contains an em-dash or en-dash"
        return None

    seen_updates: set[str] = set()
    for entry in draft.get("updates") or []:
        err = common_checks("update", entry, "body", MAX_COMMENT_CHARS, "sources")
        if err is None and entry["key"] in seen_updates:
            err = f"duplicate update for {entry['key']}"
        if err:
            reject("update", entry, err)
            continue
        seen_updates.add(entry["key"])
        accepted["updates"].append(entry)

    seen_proposals: set[str] = set()
    for entry in draft.get("close_proposals") or []:
        err = common_checks("close_proposal", entry, "reason", MAX_REASON_CHARS, "evidence")
        if err is None and entry["key"] in seen_proposals:
            err = f"duplicate close proposal for {entry['key']}"
        if err:
            reject("close_proposal", entry, err)
            continue
        seen_proposals.add(entry["key"])
        accepted["close_proposals"].append(entry)

    return accepted, rejected


def comment_adf(first_line: str, links: list[str] | None = None, footer: str | None = None) -> dict[str, Any]:
    """ADF doc for a bot comment: paragraph, optional bullet list of links, optional footer paragraph."""
    content: list[dict[str, Any]] = [
        {"type": "paragraph", "content": [{"type": "text", "text": first_line}]}
    ]
    if links:
        content.append({
            "type": "bulletList",
            "content": [
                {
                    "type": "listItem",
                    "content": [{
                        "type": "paragraph",
                        "content": [{
                            "type": "text",
                            "text": url,
                            "marks": [{"type": "link", "attrs": {"href": url}}],
                        }],
                    }],
                }
                for url in links
            ],
        })
    if footer:
        content.append({"type": "paragraph", "content": [{"type": "text", "text": footer}]})
    return {"version": 1, "type": "doc", "content": content}


def update_first_line(generated_at: str, body: str) -> str:
    return f"{BOT_TAG} Update {generated_at}: {body}"


def proposal_first_line(reason: str) -> str:
    return f"{BOT_TAG} Proposed for closure: {reason}"


def proposal_footer() -> str:
    return (
        f"To close as Done, add the label {APPROVE_LABEL} (the bot transitions it on its next run). "
        f"To dismiss, remove the label {PROPOSED_LABEL}."
    )


def adf_plain_text(body: Any) -> str:
    """Plain text of an ADF doc (dict or JSON string); plain strings pass through."""
    if isinstance(body, str):
        try:
            body = json.loads(body)
        except ValueError:
            return body.strip()
    out: list[str] = []

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            if node.get("type") == "text":
                out.append(node.get("text", ""))
            for child in node.get("content") or []:
                walk(child)

    walk(body)
    return "".join(out).strip()


def parse_jira_ts(ts: str) -> dt.datetime | None:
    """Parse '2026-12-10T10:00:00.000+0000' (or with a colon offset, or Z). None if unparseable."""
    if not ts:
        return None
    s = ts.strip().replace("Z", "+00:00")
    s = re.sub(r"([+-]\d\d)(\d\d)$", r"\1:\2", s)
    try:
        when = dt.datetime.fromisoformat(s)
    except ValueError:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=dt.timezone.utc)
    return when


def recent_bot_comment(comments: list[dict[str, Any]], now: dt.datetime,
                       cooldown_hours: int = REPOST_COOLDOWN_HOURS) -> bool:
    """True if any comment starting with BOT_TAG was created within the cooldown window."""
    for c in comments or []:
        if not adf_plain_text(c.get("body")).startswith(BOT_TAG):
            continue
        when = parse_jira_ts(c.get("created", ""))
        if when is None:
            continue
        if now - when <= dt.timedelta(hours=cooldown_hours):
            return True
    return False


def pick_done_transition(transitions: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Pick the transition into a done-category status, preferring one named exactly "Done"."""
    done = [
        t for t in transitions or []
        if (((t.get("to") or {}).get("statusCategory") or {}).get("key")) == "done"
    ]
    if not done:
        return None
    for t in done:
        if ((t.get("to") or {}).get("name") or "").strip().lower() == "done":
            return t
    return done[0]


# ------------------------------------------------------------------------------ api


class JiraClient:
    def __init__(self, site: str, email: str, token: str, dry_run: bool = False) -> None:
        self.site = site
        self.base = f"https://{site}"
        self.session = requests.Session()
        self.session.auth = (email, token)
        self.session.headers.update({"Accept": "application/json"})
        self.dry_run = dry_run

    def request(self, method: str, path: str, **kw: Any) -> requests.Response:
        """One call with 429 backoff (honours Retry-After, max MAX_429_RETRIES retries)."""
        if self.dry_run and method.upper() != "GET":
            # Central guard: a dry run must never reach the write path.
            raise RuntimeError(f"dry run attempted a write: {method} {path}")
        resp = None
        for attempt in range(MAX_429_RETRIES + 1):
            resp = self.session.request(method, self.base + path, timeout=TIMEOUT, **kw)
            if resp.status_code != 429 or attempt == MAX_429_RETRIES:
                break
            try:
                wait = float(resp.headers.get("Retry-After", ""))
            except ValueError:
                wait = 5.0 * (attempt + 1)
            wait = max(1.0, min(wait, MAX_RETRY_WAIT_S))
            print(f"  rate limited (429), waiting {int(wait)}s then retrying", file=sys.stderr)
            time.sleep(wait)
        assert resp is not None
        return resp

    def get(self, path: str, **params: Any) -> dict[str, Any]:
        resp = self.request("GET", path, params=params)
        if not resp.ok:
            raise JiraError(f"GET {path} -> HTTP {resp.status_code}: {resp.text[:300]}")
        return resp.json()

    def write(self, method: str, path: str, payload: dict[str, Any]) -> requests.Response:
        """A write. Raises JiraError on any non-2xx so callers count it as a failure."""
        resp = self.request(method, path, json=payload)
        if not resp.ok:
            raise JiraError(f"{method} {path} -> HTTP {resp.status_code}: {resp.text[:300]}")
        return resp

    # reads

    def issue(self, key: str) -> dict[str, Any]:
        return self.get(f"/rest/api/3/issue/{key}", fields=SEARCH_FIELDS)

    def children(self, parent_keys: list[str]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for i in range(0, len(parent_keys), PARENT_BATCH):
            batch = parent_keys[i:i + PARENT_BATCH]
            token = None
            while True:
                params: dict[str, Any] = {
                    "jql": f"parent in ({','.join(batch)})",
                    "fields": SEARCH_FIELDS,
                    "maxResults": 100,
                }
                if token:
                    params["nextPageToken"] = token
                data = self.get("/rest/api/3/search/jql", **params)
                out.extend(data.get("issues") or [])
                token = data.get("nextPageToken")
                if not token:
                    break
        return out

    def comments(self, key: str) -> list[dict[str, Any]]:
        data = self.get(f"/rest/api/3/issue/{key}/comment", orderBy="-created", maxResults=20)
        return data.get("comments") or []

    def transitions(self, key: str) -> list[dict[str, Any]]:
        return self.get(f"/rest/api/3/issue/{key}/transitions").get("transitions") or []

    # writes

    def add_comment(self, key: str, adf: dict[str, Any]) -> None:
        self.write("POST", f"/rest/api/3/issue/{key}/comment", {"body": adf})

    def transition(self, key: str, transition_id: str) -> None:
        self.write("POST", f"/rest/api/3/issue/{key}/transitions", {"transition": {"id": transition_id}})

    def edit_labels(self, key: str, add: list[str] | None = None, remove: list[str] | None = None) -> None:
        ops = [{"add": x} for x in add or []] + [{"remove": x} for x in remove or []]
        self.write("PUT", f"/rest/api/3/issue/{key}", {"update": {"labels": ops}})


# ---------------------------------------------------------------------------- runner


@dataclass
class RunSummary:
    epic: str
    scope_size: int = 0
    updates_posted: int = 0
    updates_skipped: int = 0
    proposals_posted: int = 0
    proposals_skipped: int = 0
    closed: int = 0
    labels_cleaned: int = 0
    rejected: int = 0
    failures: int = 0
    notes: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.failures == 0 and self.rejected == 0

    def line(self) -> str:
        return (
            f"{self.epic:<10} scope={self.scope_size} updates_posted={self.updates_posted} "
            f"updates_skipped={self.updates_skipped} proposals_posted={self.proposals_posted} "
            f"proposals_skipped={self.proposals_skipped} closed={self.closed} "
            f"labels_cleaned={self.labels_cleaned} rejected={self.rejected} failures={self.failures}"
        )


def build_scope(client: JiraClient, epic: str, max_depth: int = MAX_DEPTH) -> dict[str, dict[str, Any]]:
    """The epic plus every descendant up to max_depth levels. key -> {summary, cat, labels, depth}."""
    def entry(issue: dict[str, Any], depth: int) -> dict[str, Any]:
        f = issue.get("fields") or {}
        return {
            "summary": f.get("summary") or "",
            "cat": status_category(f),
            "labels": list(f.get("labels") or []),
            "depth": depth,
        }

    root = client.issue(epic)
    scope: dict[str, dict[str, Any]] = {epic: entry(root, 0)}
    level = [epic]
    for depth in range(1, max_depth + 1):
        if not level:
            break
        nxt: list[str] = []
        for issue in client.children(level):
            k = issue["key"]
            if k not in scope:
                scope[k] = entry(issue, depth)
                nxt.append(k)
        level = nxt
    return scope


class EpicRunner:
    def __init__(self, client: JiraClient, epic: str, drafts_dir: str, dry_run: bool,
                 now: dt.datetime | None = None) -> None:
        self.client = client
        self.epic = epic
        self.drafts_dir = drafts_dir
        self.dry_run = dry_run
        self.now = now or dt.datetime.now(dt.timezone.utc)
        self.summary = RunSummary(epic)
        self.scope: dict[str, dict[str, Any]] = {}
        self.tag = "[dry-run] would " if dry_run else ""

    def url(self, key: str) -> str:
        return browse_url(self.client.site, key)

    def fail(self, msg: str) -> None:
        self.summary.failures += 1
        print(f"ERROR {msg}", file=sys.stderr)

    def log(self, msg: str) -> None:
        print(f"[{self.epic}] {msg}")

    # -- draft

    def load_draft(self) -> dict[str, Any]:
        path = os.path.join(self.drafts_dir, f"{self.epic}.json")
        if not os.path.exists(path):
            self.log(f"no draft at {path}: nothing from Stage A, running approval sweep only")
            return {}
        try:
            with open(path, encoding="utf-8") as fh:
                draft = json.load(fh)
        except (OSError, ValueError) as exc:
            self.fail(f"[{self.epic}] cannot read draft {path}: {exc}")
            return {}
        if not isinstance(draft, dict):
            self.fail(f"[{self.epic}] draft {path} is not a JSON object")
            return {}
        if draft.get("epic") != self.epic:
            self.fail(f"[{self.epic}] draft {path} is for epic {draft.get('epic')!r}, refusing to use it")
            return {}
        return draft

    # -- approval sweep

    def sweep(self) -> None:
        for key, info in list(self.scope.items()):
            labels = info["labels"]
            if APPROVE_LABEL not in labels:
                continue
            stale = [x for x in (PROPOSED_LABEL, APPROVE_LABEL) if x in labels]
            try:
                if info["cat"] == "done":
                    self.log(f"{self.tag}remove labels {stale} on already-done {key} {self.url(key)}")
                    if not self.dry_run:
                        self.client.edit_labels(key, remove=stale)
                        info["labels"] = [x for x in labels if x not in stale]
                    self.summary.labels_cleaned += 1
                    continue
                self.close_approved(key, info, stale)
            except JiraError as exc:
                self.fail(f"[{self.epic}] sweep {key}: {exc}")

    def close_approved(self, key: str, info: dict[str, Any], stale: list[str]) -> None:
        transitions = self.client.transitions(key)
        chosen = pick_done_transition(transitions)
        if chosen is None:
            self.fail(f"[{self.epic}] {key} approved but has no transition to a done status {self.url(key)}")
            return
        to_name = (chosen.get("to") or {}).get("name")
        if self.dry_run:
            self.log(f"[dry-run] would transition {key} to {to_name} (id {chosen['id']}), "
                     f"remove labels, comment {self.url(key)}")
            info["cat"] = "done"  # so the dry run also skips progress comments here
            self.summary.closed += 1
            return
        self.client.transition(key, chosen["id"])
        # Do not trust the HTTP code: re-read the issue.
        live = self.client.issue(key)
        cat = status_category(live.get("fields") or {})
        if cat != "done":
            self.fail(f"[{self.epic}] {key} transition posted but status category is {cat!r}, not done {self.url(key)}")
            return
        info["cat"] = "done"
        self.log(f"closed {key} as {to_name} {self.url(key)}")
        self.summary.closed += 1
        try:
            self.client.edit_labels(key, remove=stale)
            info["labels"] = [x for x in info["labels"] if x not in stale]
            self.client.add_comment(key, comment_adf(f"{BOT_TAG} Closed as Done after approval."))
        except JiraError as exc:
            self.fail(f"[{self.epic}] {key} closed but follow-up failed: {exc}")

    # -- updates

    def post_updates(self, updates: list[dict[str, Any]], generated_at: str) -> None:
        for u in updates:
            key = u["key"]
            info = self.scope[key]
            if info["cat"] == "done":
                self.log(f"skip update {key}: already done {self.url(key)}")
                self.summary.updates_skipped += 1
                continue
            try:
                if recent_bot_comment(self.client.comments(key), self.now):
                    self.log(f"skip update {key}: bot commented within {REPOST_COOLDOWN_HOURS}h {self.url(key)}")
                    self.summary.updates_skipped += 1
                    continue
                adf = comment_adf(update_first_line(generated_at, u["body"]), u.get("sources") or [])
                self.log(f"{self.tag}post update on {key} {self.url(key)}")
                if not self.dry_run:
                    self.client.add_comment(key, adf)
                self.summary.updates_posted += 1
            except JiraError as exc:
                self.fail(f"[{self.epic}] update {key}: {exc}")

    # -- close proposals

    def post_proposals(self, proposals: list[dict[str, Any]]) -> None:
        for p in proposals:
            key = p["key"]
            info = self.scope[key]
            if info["cat"] == "done":
                self.log(f"skip proposal {key}: already done {self.url(key)}")
                self.summary.proposals_skipped += 1
                continue
            if PROPOSED_LABEL in info["labels"] or APPROVE_LABEL in info["labels"]:
                self.log(f"skip proposal {key}: already proposed or approved {self.url(key)}")
                self.summary.proposals_skipped += 1
                continue
            try:
                adf = comment_adf(proposal_first_line(p["reason"]), p.get("evidence") or [], proposal_footer())
                self.log(f"{self.tag}propose closure of {key} {self.url(key)}")
                if not self.dry_run:
                    # Label first: it is the rerun guard, so a failed comment never duplicates.
                    self.client.edit_labels(key, add=[PROPOSED_LABEL])
                    info["labels"].append(PROPOSED_LABEL)
                    self.client.add_comment(key, adf)
                self.summary.proposals_posted += 1
            except JiraError as exc:
                self.fail(f"[{self.epic}] proposal {key}: {exc}")

    # -- run

    def run(self) -> RunSummary:
        try:
            self.scope = build_scope(self.client, self.epic)
        except (JiraError, requests.RequestException) as exc:
            self.fail(f"[{self.epic}] cannot build scope: {exc}")
            return self.summary
        self.summary.scope_size = len(self.scope)
        self.log(f"scope: {len(self.scope)} issue(s) under {self.epic} {self.url(self.epic)}")

        draft = self.load_draft()

        # Sweep first so a just-closed issue gets no progress comment.
        self.sweep()

        accepted, rejected = validate_draft(draft, self.scope)
        for r in rejected:
            self.summary.rejected += 1
            print(f"REJECTED [{self.epic}] {r['kind']} {r['key']}: {r['reason']}", file=sys.stderr)

        generated_at = draft.get("generated_at") or dt.date.today().isoformat()
        if has_dash(str(generated_at)):
            self.fail(f"[{self.epic}] generated_at contains a dash character, skipping updates")
        else:
            self.post_updates(accepted["updates"], str(generated_at))
        self.post_proposals(accepted["close_proposals"])
        return self.summary


# ------------------------------------------------------------------------------ main


def main() -> int:
    ap = argparse.ArgumentParser(description="Post drafted Jira ticket comments and run the approval sweep.")
    ap.add_argument("--epic", help="a single epic key (must be in tickets.WATCHED_EPICS); default all")
    ap.add_argument("--dry-run", action="store_true", help="make zero write calls; print what would happen")
    ap.add_argument("--drafts-dir", default="drafts/tickets")
    args = ap.parse_args()

    if args.epic:
        if args.epic not in WATCHED_EPICS:
            print(f"ERROR: {args.epic} is not in tickets.WATCHED_EPICS ({', '.join(WATCHED_EPICS)})", file=sys.stderr)
            return 1
        epics = [args.epic]
    else:
        epics = list(WATCHED_EPICS)

    env = {k: os.environ.get(k, "") for k in ("ATLASSIAN_EMAIL", "ATLASSIAN_API_TOKEN")}
    missing = [k for k, v in env.items() if not v]
    if missing:
        print(f"ERROR: missing env: {', '.join(missing)}", file=sys.stderr)
        return 1
    site = os.environ.get("ATLASSIAN_SITE", "xsolla.atlassian.net")
    client = JiraClient(site, env["ATLASSIAN_EMAIL"], env["ATLASSIAN_API_TOKEN"], dry_run=args.dry_run)

    summaries: list[RunSummary] = []
    for epic in epics:
        print(f"\n=== {epic}{' (dry run)' if args.dry_run else ''}")
        try:
            summaries.append(EpicRunner(client, epic, args.drafts_dir, args.dry_run).run())
        except requests.RequestException as exc:
            s = RunSummary(epic)
            s.failures += 1
            print(f"ERROR [{epic}] network failure: {exc}", file=sys.stderr)
            summaries.append(s)

    print("\nSummary")
    print("-" * 60)
    for s in summaries:
        print(s.line())

    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as fh:
            fh.write("\n### Jira ticket bot\n\n")
            fh.write("| epic | scope | updates | proposals | closed | rejected | failures |\n|---|---|---|---|---|---|---|\n")
            for s in summaries:
                fh.write(f"| {s.epic} | {s.scope_size} | {s.updates_posted} | {s.proposals_posted} "
                         f"| {s.closed} | {s.rejected} | {s.failures} |\n")

    if args.dry_run:
        print("\nDry run: nothing was written.")
    bad = [s for s in summaries if not s.ok]
    if bad:
        print(f"\nFAILED: {sum(s.failures for s in bad)} failure(s), {sum(s.rejected for s in bad)} rejected entr(ies).",
              file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
