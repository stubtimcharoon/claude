#!/usr/bin/env python3
"""Put an edition on an unpublished Shop Builder site through the Xsolla CLI.

  python3 push.py editions/2027-01.json --slug <slug>          show the plan, write nothing
  python3 push.py editions/2027-01.json --slug <slug> --yes    do it

It never publishes, and it refuses a published site. Add --preview to switch on the
public preview link, which anyone who has it can open. Rerun to update the same block, or to
finish a run that stopped. It writes only to sites it created, which .site.json records.

A site the CLI creates has no common layout, so it does not open in the Shop Builder editor.
To work in the editor, make a site in Publisher Account first, then add --use-site. That adds
one new page at --path (default /bundle) and leaves the site's other pages alone.
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import time
from pathlib import Path

import build

STATE = build.ROOT / ".site.json"
NAME = "Monthly bundle page"
# The CLI starts a session before it sends each request. When that fails nothing was written,
# so it is safe to repeat. Same rule and delays as Xsolla's own AI Kit.
SESSION_ERRORS = ("publisher session bootstrap", "auto-bootstrapping publisher session")
DELAYS = (5, 10, 20)


def cli(*args):
    env = {**os.environ, "XSOLLA_REFERRER": "bundle-megapack (claude-code)"}
    for delay in (*DELAYS, None):
        r = subprocess.run(["xsolla", *args, "--json"], capture_output=True, text=True, env=env)
        detail = (r.stderr.strip() or r.stdout.strip())
        if not r.returncode or delay is None or not any(e in detail for e in SESSION_ERRORS):
            break
        time.sleep(delay)
    if r.returncode:
        raise SystemExit(f"Stopped: xsolla {args[0]} {args[1]} failed.\n{detail}")
    try:
        value = json.loads(r.stdout) if r.stdout.strip() else {}
    except ValueError:
        raise SystemExit(f"Stopped: xsolla {args[0]} {args[1]} did not answer in JSON.\n{r.stdout[:500]}") from None
    if isinstance(value, dict) and value.get("ok") is False:
        raise SystemExit(f"Stopped: xsolla {args[0]} {args[1]} was refused.\n{r.stdout}")
    return value["data"] if isinstance(value, dict) and "data" in value else value


def sb(*args):
    return cli("shopbuilder", *args)


def sites():
    value = sb("list-websites")
    if isinstance(value, dict):
        value = value.get("items", value.get("landings", []))
    return {s.get("domain") or s.get("slug") for s in value}


def at_path(site, wanted):
    # Shop Builder returns a path as "/" on some sites and {"pathSegment": "/"} on others.
    def path(p):
        v = p.get("path")
        return v.get("pathSegment") if isinstance(v, dict) else v
    return next((p for p in site.get("pages", []) if path(p) == wanted), None)


def block_ids(page):
    return [b["_id"] for b in page.get("blocks", [])]


def load_state():
    if not STATE.exists():
        return {}
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except ValueError:
        raise SystemExit(f"Stopped: {STATE.name} is damaged. Restore it, or delete it and use a new slug.") from None


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("edition", type=Path)
    p.add_argument("--slug", required=True)
    p.add_argument("--yes", action="store_true")
    p.add_argument("--preview", action="store_true")
    p.add_argument("--use-site", action="store_true", help="add the page to a site made in Publisher Account")
    p.add_argument("--path", help="page address: / on a new site, /bundle with --use-site")
    a = p.parse_args()
    where = a.path or ("/bundle" if a.use_site else "/")
    if not re.fullmatch(r"/[a-z0-9-]*", where):
        raise SystemExit("Stopped: --path must look like /bundle.")

    def home(site):
        return at_path(site, where)

    ed = json.loads(a.edition.read_text(encoding="utf-8"))
    bad = build.problems(ed)
    if bad:
        raise SystemExit("Not ready:\n- " + "\n- ".join(bad))

    cfg = cli("config", "list")
    cfg = cfg.get("config", cfg)
    merchant, project = (cfg.get(k) or cfg.get(k.replace("_", "-")) for k in ("merchant_id", "project_id"))
    if not (merchant and project):
        raise SystemExit("Stopped: set the project first with xsolla config set merchant-id and project-id.")
    if str(cfg.get("sandbox")).lower() == "true":
        raise SystemExit("Stopped: Shop Builder has no sandbox. Run: xsolla config set sandbox false")

    # Ask Shop Builder's own checker before writing anything.
    draft = build.source(ed, {n: f"https://cdn.xsolla.net/{n}.webp" for n in build.names(ed)})
    check = sb("validate-ai-block", "--component-code", draft)
    if check.get("valid") is not True:
        raise SystemExit("Stopped: Shop Builder's code check refused the block.\n" + json.dumps(check, indent=2))

    exists = a.slug in sites()
    state = load_state()
    key = f"{project}/{a.slug}"
    if not exists:
        state.pop(key, None)  # never made, or deleted since
    mine = state.setdefault(key, {"assets": {}})
    if a.use_site and not exists:
        raise SystemExit(f"Stopped: no site {a.slug} in this project. Make it in Publisher Account first.")
    site = page = None
    if exists:
        site = sb("get-structure", "--slug", a.slug)
        if site.get("published") not in (None, False):
            raise SystemExit("Stopped: this site is published. Use another slug.")
        page = home(site)
        if a.use_site and mine.get("landingId") != site["_id"]:
            if page:
                raise SystemExit(f"Stopped: this site already has a page at {where}. Pick another --path.")
            mine.clear()
            mine.update(assets={}, landingId=site["_id"], typed=True, path=where)
        if mine.get("landingId") != site["_id"]:
            raise SystemExit("Stopped: this script has no record of making this site. Use another slug, or --use-site "
                             "to add a page to it.")
        if mine.get("path", "/") != where:
            raise SystemExit(f"Stopped: this script's page is at {mine.get('path', '/')}. Pass that as --path.")
        if page and mine.get("pageId") not in (None, page["_id"]):
            raise SystemExit("Stopped: the page was replaced in the editor. Use another slug.")
        if page and mine.get("elementId") and mine["elementId"] not in block_ids(page):
            for k in ("blockId", "elementId", "placed", "before"):  # removed in the editor
                mine.pop(k, None)
        if page and mine.get("before") is not None and not mine.get("elementId"):
            extra = [i for i in block_ids(page) if i not in mine["before"]]
            if extra and not mine.get("blockId"):
                raise SystemExit("Stopped: the last run ended while creating the block, and the page now has a block "
                                 f"this script has no ID for ({', '.join(extra)}). Remove it in the editor, then rerun.")
    print(f"Project {project}, merchant {merchant}\nSite {a.slug}: {'update' if exists else 'create'}, unpublished"
          f"\nPage {where}: {'update' if page else 'create'}"
          f"\nBlock: {'update' if mine.get('blockId') else 'create'} \"{NAME}\", {len(ed['games'])} games, {ed['edition']}"
          f"\nPublic preview link: {'on' if a.preview else 'unchanged'}")
    if not exists or not site.get("layouts"):
        print("This site has no common layout, so it will not open in the Shop Builder editor. "
              "To use the editor, make the site in Publisher Account and add --use-site.")
    if ed.get("sample"):
        print("Sample edition: the page will say it is a draft.")
    if not a.yes:
        print("Nothing written. Add --yes to do this.")
        return

    def save(**kw):
        mine.update(kw)
        part = STATE.with_suffix(".part")
        part.write_text(json.dumps(state, indent=2), encoding="utf-8")
        part.replace(STATE)

    def read():
        return sb("get-structure", "--slug", a.slug)

    # Each step is recorded once it is done, so a rerun picks up where a stopped run ended.
    if not exists:
        save(landingId=sb("create-website", "--slug", a.slug).get("_id"), path=where)
        if a.slug not in sites():
            raise SystemExit("Stopped: Shop Builder used another slug, so this one is taken. Check list-websites.")
        site = read()
        save(landingId=site["_id"])
    if not mine.get("typed"):
        sb("set-landing-type", "--slug", a.slug, "--type", "store")
        save(typed=True)
        site = read()
    if not home(site):
        # "blank" comes with a header and a footer, and no sidebar.
        sb("add-page", "--slug", a.slug, "--name", "Bundle", "--path", where, "--type", "blank")
        site = read()
    page = home(site)
    if not page:
        raise SystemExit("Stopped: the page was not created.")
    save(pageId=page["_id"])

    urls = {}
    for n in build.names(ed):
        f = build.ROOT / "assets" / f"{n}.webp"
        sha = hashlib.sha256(f.read_bytes()).hexdigest()
        if mine["assets"].get(n, {}).get("sha") != sha:
            url = sb("upload-asset", "--landing-id", site["_id"], "--file", str(f), "--type", "image")["url"]
            mine["assets"][n] = {"sha": sha, "url": url}
            save()
        urls[n] = mine["assets"][n]["url"]
    code = build.source(ed, urls)

    if mine.get("blockId"):
        sb("update-ai-block", "--id", mine["blockId"], "--component-code", code, "--name", NAME)
    else:
        save(before=block_ids(page))
        made = sb("create-custom-block", "--landing-id", site["_id"], "--page-id", page["_id"], "--name", NAME,
                  "--component-code", code)
        save(blockId=made["blockId"])
    if not mine.get("placed"):
        ids = block_ids(home(read()))
        new = [i for i in ids if i not in mine["before"]]
        if len(new) != 1:
            raise SystemExit(f"Stopped: expected one new block on the page and found {len(new)}. Check it in the editor.")
        save(elementId=new[0])
        if len(ids) > 2 and ids[1] != new[0]:  # between the header and the footer
            sb("move-block", "--landing-id", site["_id"], "--page-id", page["_id"],
               "--source", str(ids.index(new[0])), "--destination", "1")
            if block_ids(home(read()))[1] != new[0]:
                raise SystemExit("Stopped: the block did not move above the footer. Rerun, or move it in the editor.")
        save(placed=True)
    if a.preview:
        sb("enable-preview", "--slug", a.slug)
        token = (read().get("publicPreview") or {}).get("lastToken")
        print(f"Preview: https://preview.xsollasitebuilder.com/{a.slug}?publicToken={token}" if token
              else "Preview: open it from the editor in Publisher Account.")
    print(f"Editor: https://publisher.xsolla.com/{merchant}/projects/{project}/site-builder/{a.slug}/editor")
    print("Close the editor tab before you run this again: an open tab overwrites changes made here.")
    print("Done. The site is not published. Check it at 1440 and 390 px before sharing.")


if __name__ == "__main__":
    main()
