"""Runs push.py against a stand-in `xsolla` command. It proves our order of calls and our
stops, not Shop Builder's behaviour. Run: python3 test_push.py"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import build

ROOT = Path(__file__).resolve().parent
FAKE = r'''#!/usr/bin/env python3
import json, os, sys
f = os.environ["FAKE_DB"]; db = json.load(open(f)); a = [x for x in sys.argv[1:] if x != "--json"]; c = a[1]
o = {a[i][2:]: a[i + 1] for i in range(2, len(a) - 1) if a[i].startswith("--")}
db["calls"].append(c); out = {}; s = db["site"]
def stop(text): json.dump(db, open(f, "w")); print(text, file=sys.stderr); sys.exit(1)
fail = db["fail"].pop(c, None)
if fail == "session": stop("publisher session bootstrap failed")
if fail == "before": stop("HTTP 500")
if c == "list": out = {"merchant_id": 1, "project_id": 2, "sandbox": db["sandbox"]}
if c == "validate-ai-block": out = {"valid": db["valid"], "violations": []}
if c == "list-websites": out = [{"domain": s["slug"]}] if s else []
if c == "create-website": db["site"] = {"slug": o["slug"] + db["suffix"], "_id": "L", "pages": [], "published": None}; out = db["site"]
if c == "set-landing-type": s["type"] = o["type"]
if c == "add-page": s["pages"].append({"_id": "P", "path": db["home"] if o["path"] == "/" else o["path"], "blocks": [{"_id": "head"}, {"_id": "foot"}]})
if c == "get-structure": out = s
if c == "upload-asset": out = {"url": "https://cdn.test/" + os.path.basename(o["file"])}
if c == "create-custom-block":
    s["pages"][-1]["blocks"].append({"_id": "B"}); out = {"blockId": "AI"}
if c == "update-ai-block": assert o["id"] == "AI"
if c in ("create-custom-block", "update-ai-block"): db["code"] = o["component-code"]
if c == "move-block": b = s["pages"][-1]["blocks"]; b.insert(int(o["destination"]), b.pop(int(o["source"])))
if c == "enable-preview": s["publicPreview"] = {"lastToken": "T"}
if fail == "after": stop("HTTP 502")
json.dump(db, open(f, "w")); print(json.dumps({"ok": True, "data": out}))
'''


class Push(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = Path(self.tmp.name)
        (t / "bin").mkdir()
        (t / "bin/xsolla").write_text(FAKE)
        (t / "bin/xsolla").chmod(0o755)
        for n in ("build.py", "push.py"):
            (t / n).write_text((ROOT / n).read_text().replace("(5, 10, 20)", "(0, 0, 0)"))
        for n in ("src", "editions"):
            (t / n).symlink_to(ROOT / n)
        shutil.copytree(ROOT / "assets", t / "assets")
        self.t = t
        self.put(calls=[], site=None, sandbox=False, valid=True, suffix="", fail={}, home="/")

    def tearDown(self):
        self.tmp.cleanup()

    def put(self, **kw):
        f = self.t / "db"
        db = json.loads(f.read_text()) if f.exists() else {}
        f.write_text(json.dumps({**db, **kw}))

    def db(self):
        return json.loads((self.t / "db").read_text())

    def push(self, *args):
        env = {**os.environ, "PATH": f"{self.t}/bin:{os.environ['PATH']}", "FAKE_DB": str(self.t / "db")}
        return subprocess.run([sys.executable, str(self.t / "push.py"), "editions/2027-01.json", "--slug", "demo", *args],
                              cwd=self.t, env=env, capture_output=True, text=True)

    WRITES = {"create-website", "set-landing-type", "add-page", "upload-asset", "create-custom-block", "update-ai-block",
              "move-block", "enable-preview"}

    def stopped(self, r, word):
        self.assertNotEqual(r.returncode, 0)
        self.assertIn(word, r.stderr)
        self.assertFalse(self.WRITES & set(self.db()["calls"]))

    def test_plan_writes_nothing(self):
        r = self.push()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(self.WRITES & set(self.db()["calls"]))

    def test_create_then_update(self):
        r = self.push("--yes", "--preview")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("publicToken=T", r.stdout)
        db = self.db()
        self.assertEqual([b["_id"] for b in db["site"]["pages"][0]["blocks"]], ["head", "B", "foot"])
        self.assertNotIn("__ASSETS__", db["code"])
        self.assertIn("https://cdn.test/gigabash-cart.webp", db["code"])
        self.put(calls=[])
        r = self.push("--yes")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.WRITES & set(self.db()["calls"]), {"update-ai-block"})

    def test_stops(self):
        self.put(sandbox=True)
        self.stopped(self.push("--yes"), "sandbox")
        self.put(sandbox=False, valid=False)
        self.stopped(self.push("--yes"), "code check")
        self.put(valid=True, site={"slug": "demo", "_id": "L", "published": True, "pages": []})
        self.stopped(self.push("--yes"), "published")
        self.put(site={"slug": "demo", "_id": "L", "published": None, "pages": [{"_id": "X", "path": "/", "blocks": []}]})
        self.stopped(self.push("--yes"), "no record")
        self.put(site={"slug": "demo", "_id": "L", "published": None, "pages": []})
        self.stopped(self.push("--yes"), "no record")
        (self.t / ".site.json").write_text("{")
        self.stopped(self.push("--yes"), "damaged")

    def test_page_on_a_site_made_in_publisher_account(self):
        first = {"_id": "X", "path": "/", "blocks": [{"_id": "theirs"}]}
        self.put(site={"slug": "demo", "_id": "L", "published": None, "layouts": ["C"], "pages": [first]})
        self.stopped(self.push("--yes"), "--use-site")
        self.stopped(self.push("--yes", "--use-site", "--path", "/"), "already has a page")
        for _ in range(2):
            r = self.push("--yes", "--use-site")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertNotIn("no common layout", r.stdout)
            pages = self.db()["site"]["pages"]
            self.assertEqual(pages[0], first)
            self.assertEqual([len(pages), pages[1]["path"]], [2, "/bundle"])
            self.assertEqual([b["_id"] for b in pages[1]["blocks"]], ["head", "B", "foot"])
        self.assertNotIn("set-landing-type", self.db()["calls"])
        self.put(site=None)
        self.assertIn("no site demo", self.push("--yes", "--use-site").stderr)

    def test_taken_slug(self):
        self.put(suffix="-x1")
        r = self.push("--yes")
        self.assertIn("taken", r.stderr)
        self.assertNotIn("add-page", self.db()["calls"])

    def good(self):
        """The page is complete: typed site, one block, between the header and the footer."""
        r = self.push("--yes")
        self.assertEqual(r.returncode, 0, r.stderr)
        site = self.db()["site"]
        self.assertEqual(site["type"], "store")
        self.assertEqual([b["_id"] for b in site["pages"][0]["blocks"]], ["head", "B", "foot"])

    def test_rerun_finishes_a_stopped_run(self):
        cases = [(c, w) for c in ("set-landing-type", "add-page", "upload-asset", "move-block") for w in ("before", "after")]
        for command, when in [*cases, ("create-custom-block", "before")]:
            with self.subTest(command=command, when=when):
                (self.t / ".site.json").unlink(missing_ok=True)
                self.put(site=None, fail={command: when})
                self.assertNotEqual(self.push("--yes").returncode, 0)
                self.good()

    def test_block_created_but_not_reported(self):
        self.put(fail={"create-custom-block": "after"})
        self.assertNotEqual(self.push("--yes").returncode, 0)
        self.assertIn("Remove it in the editor", self.push("--yes").stderr)
        site = self.db()["site"]
        site["pages"][0]["blocks"].pop()
        self.put(site=site)
        self.good()

    def test_session_error_is_retried(self):
        self.put(fail={"add-page": "session"}, home={"pathSegment": "/", "type": "static"})
        self.good()

    def test_block_or_site_removed_in_the_editor(self):
        self.good()
        site = self.db()["site"]
        site["pages"][0]["blocks"].pop(1)
        self.put(site=site)
        self.good()
        self.put(site=None)
        self.good()

    def test_changed_art_of_the_same_size(self):
        self.good()
        art = self.t / "assets/gigabash-cart.webp"
        data = art.read_bytes()
        art.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
        self.put(calls=[])
        self.good()
        self.assertEqual(self.db()["calls"].count("upload-asset"), 1)


class Launch(unittest.TestCase):
    def check(self, word=None, **kw):
        ed = json.loads((ROOT / "editions/2027-01.json").read_text(encoding="utf-8"))
        ed.update(sample=False, delivery="email", bundle={"projectId": 5, "sku": "pack", "testMode": False},
                  startsAt="2090-01-01T00:00:00Z", endsAt="2090-02-01T00:00:00Z")
        ed.update(kw)
        got = build.problems(ed, launch=True)
        self.assertEqual(len(got), 1 if word else 0, got)
        if word:
            self.assertIn(word, got[0])

    def test_launch_gate(self):
        self.check()
        self.check("passed", startsAt="2020-01-01T00:00:00Z", endsAt="2020-02-01T00:00:00Z")
        self.check("projectId", bundle={"projectId": "TODO", "sku": "pack"})
        self.check("sku", bundle={"projectId": 5, "sku": "TODO"})
        self.check("bundle", bundle={"projectId": 5, "sku": "pack", "testMode": True})
        self.check("time zone", startsAt="2090-01-01T00:00:00")
        self.check("endsAt is missing", endsAt=None)
        for key in ("edition", "name", "platform", "priceCheckedOn"):
            self.check("missing " + key, **{key: ""})
        self.check("links.refunds", links={"support": "https://help.xsolla.com/"})
        self.check("charity", charity={"name": "A", "title": "B", "text": "C"})
        self.check("sign the buyer in", delivery="backpack", checkoutPassesXsollaId=True)


if __name__ == "__main__":
    unittest.main()
