#!/usr/bin/env python3
"""Put an edition on an unpublished Shop Builder site through the Xsolla CLI.

  python3 push.py editions/2027-01.json --slug <slug>          show the plan, write nothing
  python3 push.py editions/2027-01.json --slug <slug> --yes    do it

It never publishes, and it refuses a published site. Add --preview to switch on the
public preview link, which anyone who has it can open. Rerun to update the same block.
"""
import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

import build

STATE = build.ROOT / ".site.json"
NAME = "Monthly bundle page"


def cli(*args):
    env = {**os.environ, "XSOLLA_REFERRER": "bundle-megapack (claude-code)"}
    r = subprocess.run(["xsolla", *args, "--json"], capture_output=True, text=True, env=env)
    if r.returncode:
        detail = (r.stderr or r.stdout).strip()
        raise SystemExit(f"Stopped: xsolla {args[0]} {args[1]} failed.\n{detail}")
    value = json.loads(r.stdout) if r.stdout.strip() else {}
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


def home(site):
    return next((p for p in site.get("pages", []) if p.get("path") == "/"), None)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("edition", type=Path)
    p.add_argument("--slug", required=True)
    p.add_argument("--yes", action="store_true")
    p.add_argument("--preview", action="store_true")
    a = p.parse_args()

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

    known = sites()
    exists = a.slug in known
    state = json.loads(STATE.read_text()) if STATE.exists() else {}
    key = f"{project}/{a.slug}"
    mine = state.setdefault(key, {"assets": {}})
    if exists:
        site = sb("get-structure", "--slug", a.slug)
        if site.get("published") not in (None, False):
            raise SystemExit("Stopped: this site is published. Use another slug.")
        page = home(site)
        if page and not mine.get("pageId") == page["_id"]:
            raise SystemExit("Stopped: this site already has a home page that this script did not make. Use another slug.")
    print(f"Project {project}, merchant {merchant}\nSite {a.slug}: {'update' if exists else 'create'}, unpublished"
          f"\nBlock: {'update' if mine.get('blockId') else 'create'} \"{NAME}\", {len(ed['games'])} games, {ed['edition']}"
          f"\nPublic preview link: {'on' if a.preview else 'unchanged'}")
    if not a.yes:
        print("Nothing written. Add --yes to do this.")
        return

    def save():
        STATE.write_text(json.dumps(state, indent=2))

    if not exists:
        sb("create-website", "--slug", a.slug)
        if a.slug not in sites():
            raise SystemExit("Stopped: Shop Builder used another slug, so this one is taken. Check list-websites.")
        sb("set-landing-type", "--slug", a.slug, "--type", "store")
        site = sb("get-structure", "--slug", a.slug)
    if not home(site):
        # "blank" comes with a header and a footer, and no sidebar.
        sb("add-page", "--slug", a.slug, "--name", "Bundle", "--path", "/", "--type", "blank")
        site = sb("get-structure", "--slug", a.slug)
    page = home(site)
    if not page:
        raise SystemExit("Stopped: the home page was not created.")
    mine["pageId"] = page["_id"]
    save()

    for n in build.names(ed):
        f = build.ROOT / "assets" / f"{n}.webp"
        stamp = f"{n}:{f.stat().st_size}"
        if stamp not in mine["assets"]:
            mine["assets"][stamp] = sb("upload-asset", "--landing-id", site["_id"], "--file", str(f), "--type", "image")["url"]
            save()
    urls = {k.split(":")[0]: v for k, v in mine["assets"].items()}
    code = build.source(ed, urls)

    if mine.get("blockId"):
        sb("update-ai-block", "--id", mine["blockId"], "--component-code", code, "--name", NAME)
    else:
        before = {b["_id"] for b in page.get("blocks", [])}
        made = sb("create-custom-block", "--landing-id", site["_id"], "--page-id", page["_id"], "--name", NAME,
                  "--component-code", code)
        mine["blockId"] = made["blockId"]
        save()
        blocks = home(sb("get-structure", "--slug", a.slug)).get("blocks", [])
        at = next((i for i, b in enumerate(blocks) if b["_id"] not in before), None)
        if at is None:
            raise SystemExit("Stopped: the block was created but is not on the page. Check it in the editor.")
        if at != 1 and len(blocks) > 2:  # between the header and the footer
            sb("move-block", "--landing-id", site["_id"], "--page-id", page["_id"], "--source", str(at), "--destination", "1")
    if a.preview:
        sb("enable-preview", "--slug", a.slug)
        token = (sb("get-structure", "--slug", a.slug).get("publicPreview") or {}).get("lastToken")
        print(f"Preview: https://preview.xsollasitebuilder.com/{a.slug}?publicToken={token}" if token
              else "Preview: open it from the editor in Publisher Account.")
    print("Done. The site is not published. Check it at 1440 and 390 px before sharing.")


if __name__ == "__main__":
    main()
