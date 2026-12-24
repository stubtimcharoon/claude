#!/usr/bin/env python3
"""Build one edition: check its JSON, then fill the block source with it.

  python3 build.py editions/2027-01.json              review page in dist/preview/
  python3 build.py editions/2027-01.json --launch     also refuse anything not ready for buyers
"""
import argparse
import json
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
KINDS = ("cover", "cart")


def https(value):
    return isinstance(value, str) and value.startswith("https://")


def moment(ed, key, out):
    try:
        t = datetime.fromisoformat(str(ed.get(key)).replace("Z", "+00:00"))
    except ValueError:
        out.append(f"{key} is missing or not a date like 2027-01-29T00:00:00Z")
        return None
    if t.tzinfo is None:
        out.append(f"{key} has no time zone: end it with Z")
        return None
    return t


def problems(ed, launch=False):
    out = []
    games = ed.get("games") or []
    ids = [g.get("id") for g in games]
    if not ids:
        out.append("no games")
    if len(set(ids)) != len(ids):
        out.append("two games share an id")
    for g in games:
        value = g.get("value")
        if isinstance(value, bool) or not (isinstance(value, (int, float)) and value > 0):
            out.append(f"{g.get('id')}: value must be a price above 0")
        for key in ("title", "text"):
            if not g.get(key):
                out.append(f"{g.get('id')}: missing {key}")
        if g.get("trailer") and not https(g["trailer"]):
            out.append(f"{g.get('id')}: trailer must be an https link")
        for kind in KINDS:
            if not (ROOT / "assets" / f"{g.get('id')}-{kind}.webp").is_file():
                out.append(f"missing assets/{g.get('id')}-{kind}.webp")
    for key in ("edition", "name", "platform", "priceCheckedOn"):
        if not ed.get(key):
            out.append(f"missing {key}")
    for key in ("refunds", "support"):
        if not https((ed.get("links") or {}).get(key)):
            out.append(f"links.{key} must be an https link")
    charity = ed.get("charity")
    if charity and not (all(charity.get(k) for k in ("name", "title", "text")) and https(charity.get("url"))):
        out.append("charity needs name, title, text and an https url")
    starts, ends = moment(ed, "startsAt", out), moment(ed, "endsAt", out)
    if starts and ends and ends <= starts:
        out.append("endsAt is not after startsAt")
    if ed.get("delivery") not in ("backpack", "email"):
        out.append("delivery must be backpack or email")
    if ed.get("resale") and ed.get("delivery") != "backpack":
        out.append("resale needs delivery: backpack")
    if chr(0x2014) in json.dumps(ed, ensure_ascii=False):
        out.append("an em-dash is in the copy")
    b = ed.get("bundle")
    if not isinstance(b, dict):
        out.append("missing bundle")
        b = {}
    if ed.get("sample") and not (b.get("projectId") and b.get("sku")) and not ed.get("samplePrice"):
        out.append("a sample edition needs samplePrice")
    if launch:
        if ed.get("sample"):
            out.append("sample is still true: lineup, price and dates are not confirmed")
        if ends and ends <= datetime.now(timezone.utc):
            out.append("endsAt has already passed")
        if not str(b.get("projectId") or "").isdigit():
            out.append("bundle.projectId is not set to a project number")
        if str(b.get("sku") or "").strip().lower() in ("", "todo", "tbd", "sku", "xxx"):
            out.append("bundle.sku is not set")
        if b.get("testMode"):
            out.append("bundle.testMode is still true")
        # Remove these two only when the block and the services behind them really work.
        if ed.get("delivery") == "backpack":
            out.append("delivery is backpack, but the block's checkout does not sign the buyer in and Backpack "
                       "does not take key bundles yet, so keys would go out by email only")
        if ed.get("resale"):
            out.append("resale is on, but the marketplace does not take game keys yet")
    return out


def source(ed, assets):
    code = (ROOT / "src" / "megapack-block.tsx").read_text(encoding="utf-8")
    code = code.replace("__EDITION__", json.dumps(ed, ensure_ascii=False))
    return code.replace("__ASSETS__", json.dumps(assets))


def names(ed):
    return [f"{g['id']}-{kind}" for g in ed["games"] for kind in KINDS]


def preview(ed, out):
    shutil.rmtree(out, ignore_errors=True)
    (out / "assets").mkdir(parents=True)
    for n in names(ed):
        shutil.copy(ROOT / "assets" / f"{n}.webp", out / "assets")
    shutil.copy(ROOT / "preview" / "xsolla-mall-logo.svg", out / "assets")
    code = source(ed, {n: f"assets/{n}.webp" for n in names(ed)})
    code = re.sub(r'^import .* from "react";', "const { useEffect, useRef, useState } = React;", code, flags=re.M)
    code = code.replace("export default function", "function")
    code += "\n" + (ROOT / "preview" / "review.tsx").read_text(encoding="utf-8")
    tsx = out / "block.tsx"
    tsx.write_text(code, encoding="utf-8")
    # noCheck: this step only strips types for the review page. Shop Builder compiles the real block.
    subprocess.run(["tsc", str(tsx), "--jsx", "react", "--target", "es2020", "--noCheck"], check=True)
    tsx.unlink()
    shutil.copy(ROOT / "preview" / "index.html", out / "index.html")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("edition", type=Path)
    p.add_argument("--launch", action="store_true")
    a = p.parse_args()
    ed = json.loads(a.edition.read_text(encoding="utf-8"))
    bad = problems(ed, a.launch)
    if bad:
        print("Not ready:\n- " + "\n- ".join(bad), file=sys.stderr)
        return 1
    preview(ed, ROOT / "dist" / "preview")
    print("Built dist/preview/index.html")
    return 0


if __name__ == "__main__":
    sys.exit(main())
