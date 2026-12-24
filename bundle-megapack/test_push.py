"""Runs push.py against a stand-in `xsolla` command. It proves our order of calls and our
stops, not Shop Builder's behaviour. Run: python3 test_push.py"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FAKE = r'''#!/usr/bin/env python3
import json, os, sys
f = os.environ["FAKE_DB"]; db = json.load(open(f)); a = [x for x in sys.argv[1:] if x != "--json"]; c = a[1]
o = {a[i][2:]: a[i + 1] for i in range(2, len(a) - 1) if a[i].startswith("--")}
db["calls"].append(c); out = {}; s = db["site"]
if c == "list": out = {"merchant_id": 1, "project_id": 2, "sandbox": db["sandbox"]}
if c == "validate-ai-block": out = {"valid": db["valid"], "violations": []}
if c == "list-websites": out = [{"domain": s["slug"]}] if s else []
if c == "create-website": db["site"] = {"slug": o["slug"] + db["suffix"], "_id": "L", "pages": [], "published": None}
if c == "add-page": s["pages"].append({"_id": "P", "path": "/", "blocks": [{"_id": "head"}, {"_id": "foot"}]})
if c == "get-structure": out = s
if c == "upload-asset": out = {"url": "https://cdn.test/" + os.path.basename(o["file"])}
if c == "create-custom-block":
    s["pages"][0]["blocks"].append({"_id": "B"}); db["code"] = o["component-code"]; out = {"blockId": "AI"}
if c == "update-ai-block": assert o["id"] == "AI"
if c == "move-block": b = s["pages"][0]["blocks"]; b.insert(int(o["destination"]), b.pop(int(o["source"])))
if c == "enable-preview": s["publicPreview"] = {"lastToken": "T"}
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
            (t / n).write_text((ROOT / n).read_text())
        for n in ("assets", "src", "editions"):
            (t / n).symlink_to(ROOT / n)
        self.t = t
        self.put(calls=[], site=None, sandbox=False, valid=True, suffix="")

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
        self.stopped(self.push("--yes"), "did not make")

    def test_taken_slug(self):
        self.put(suffix="-x1")
        r = self.push("--yes")
        self.assertIn("taken", r.stderr)
        self.assertNotIn("add-page", self.db()["calls"])


if __name__ == "__main__":
    unittest.main()
