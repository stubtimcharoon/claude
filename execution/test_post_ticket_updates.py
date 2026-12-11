"""Unit tests for the pure logic of post_ticket_updates. No network, no credentials."""

import datetime as dt
import unittest

from post_ticket_updates import (
    comment_adf,
    has_dash,
    pick_done_transition,
    proposal_footer,
    recent_bot_comment,
    validate_draft,
)
from tickets import APPROVE_LABEL, BOT_TAG, MAX_COMMENT_CHARS, MAX_REASON_CHARS, PROPOSED_LABEL

EM = chr(0x2014)
EN = chr(0x2013)
NOW = dt.datetime(2026, 12, 11, 12, 0, tzinfo=dt.timezone.utc)
SCOPE = {"MED-408": {}, "MED-411": {}, "MED-412": {}}


def bot_comment(hours_ago: float, text: str = BOT_TAG + " Update 2026-12-08: x") -> dict:
    created = NOW - dt.timedelta(hours=hours_ago)
    return {
        "created": created.strftime("%Y-%m-%dT%H:%M:%S.000+0000"),
        "body": {"version": 1, "type": "doc",
                 "content": [{"type": "paragraph", "content": [{"type": "text", "text": text}]}]},
    }


def upd(key="MED-411", body="Shipped the thing."):
    return {"key": key, "body": body, "sources": ["https://example.com/a"]}


class ValidateDraftTests(unittest.TestCase):
    def test_valid_entries_accepted(self):
        draft = {"updates": [upd()], "close_proposals": [{"key": "MED-412", "reason": "Looks done.", "evidence": []}]}
        accepted, rejected = validate_draft(draft, SCOPE)
        self.assertEqual(rejected, [])
        self.assertEqual(len(accepted["updates"]), 1)
        self.assertEqual(len(accepted["close_proposals"]), 1)

    def test_out_of_scope_key_rejected(self):
        accepted, rejected = validate_draft({"updates": [upd("OTHER-1")]}, SCOPE)
        self.assertEqual(accepted["updates"], [])
        self.assertEqual(len(rejected), 1)
        self.assertIn("outside", rejected[0]["reason"])

    def test_out_of_scope_close_proposal_rejected(self):
        draft = {"close_proposals": [{"key": "OTHER-9", "reason": "done"}]}
        accepted, rejected = validate_draft(draft, SCOPE)
        self.assertEqual(accepted["close_proposals"], [])
        self.assertEqual(len(rejected), 1)

    def test_em_dash_rejected(self):
        for ch in (EM, EN):
            accepted, rejected = validate_draft({"updates": [upd(body=f"done {ch} mostly")]}, SCOPE)
            self.assertEqual(accepted["updates"], [])
            self.assertEqual(len(rejected), 1)

    def test_overlong_body_rejected_and_boundary_accepted(self):
        accepted, rejected = validate_draft({"updates": [upd(body="a" * (MAX_COMMENT_CHARS + 1))]}, SCOPE)
        self.assertEqual(len(rejected), 1)
        accepted, rejected = validate_draft({"updates": [upd(body="a" * MAX_COMMENT_CHARS)]}, SCOPE)
        self.assertEqual(rejected, [])

    def test_overlong_reason_rejected(self):
        draft = {"close_proposals": [{"key": "MED-412", "reason": "a" * (MAX_REASON_CHARS + 1)}]}
        _, rejected = validate_draft(draft, SCOPE)
        self.assertEqual(len(rejected), 1)

    def test_empty_body_rejected(self):
        _, rejected = validate_draft({"updates": [upd(body="   ")]}, SCOPE)
        self.assertEqual(len(rejected), 1)

    def test_duplicate_update_key_rejected_first_kept(self):
        draft = {"updates": [upd("MED-411", "first"), upd("MED-411", "second"), upd("MED-412", "other")]}
        accepted, rejected = validate_draft(draft, SCOPE)
        self.assertEqual([u["body"] for u in accepted["updates"]], ["first", "other"])
        self.assertEqual(len(rejected), 1)
        self.assertIn("duplicate", rejected[0]["reason"])

    def test_one_bad_entry_does_not_block_others(self):
        draft = {"updates": [upd("OTHER-1"), upd("MED-411")]}
        accepted, rejected = validate_draft(draft, SCOPE)
        self.assertEqual(len(accepted["updates"]), 1)
        self.assertEqual(len(rejected), 1)

    def test_empty_draft(self):
        accepted, rejected = validate_draft({}, SCOPE)
        self.assertEqual(accepted, {"updates": [], "close_proposals": []})
        self.assertEqual(rejected, [])

    def test_non_url_source_rejected(self):
        e = upd()
        e["sources"] = ["not a url"]
        _, rejected = validate_draft({"updates": [e]}, SCOPE)
        self.assertEqual(len(rejected), 1)


class RecentBotCommentTests(unittest.TestCase):
    def test_true_within_48h(self):
        self.assertTrue(recent_bot_comment([bot_comment(47)], NOW))

    def test_false_at_49h(self):
        self.assertFalse(recent_bot_comment([bot_comment(49)], NOW))

    def test_false_for_non_bot_comment(self):
        self.assertFalse(recent_bot_comment([bot_comment(1, "just a human note")], NOW))

    def test_any_recent_among_many(self):
        self.assertTrue(recent_bot_comment([bot_comment(100), bot_comment(2)], NOW))

    def test_empty(self):
        self.assertFalse(recent_bot_comment([], NOW))


class PickDoneTransitionTests(unittest.TestCase):
    @staticmethod
    def t(tid, name, cat):
        return {"id": tid, "name": "go " + name, "to": {"name": name, "statusCategory": {"key": cat}}}

    def test_prefers_exact_done(self):
        ts = [self.t("1", "In Progress", "indeterminate"), self.t("2", "Won't Do", "done"), self.t("3", "done", "done")]
        self.assertEqual(pick_done_transition(ts)["id"], "3")

    def test_falls_back_to_other_done_category(self):
        ts = [self.t("1", "In Progress", "indeterminate"), self.t("2", "Closed", "done")]
        self.assertEqual(pick_done_transition(ts)["id"], "2")

    def test_none_when_no_done_category(self):
        ts = [self.t("1", "In Progress", "indeterminate"), self.t("2", "To Do", "new")]
        self.assertIsNone(pick_done_transition(ts))
        self.assertIsNone(pick_done_transition([]))


class CommentAdfTests(unittest.TestCase):
    def test_shape_tag_and_links(self):
        links = ["https://example.com/a", "https://example.com/b"]
        doc = comment_adf(f"{BOT_TAG} Update 2026-12-11: body", links)
        self.assertEqual(doc["version"], 1)
        self.assertEqual(doc["type"], "doc")
        first_text = doc["content"][0]["content"][0]
        self.assertEqual(first_text["type"], "text")
        self.assertTrue(first_text["text"].startswith(BOT_TAG))
        bullets = doc["content"][1]
        self.assertEqual(bullets["type"], "bulletList")
        self.assertEqual(len(bullets["content"]), 2)
        for item, url in zip(bullets["content"], links):
            node = item["content"][0]["content"][0]
            self.assertEqual(node["text"], url)
            self.assertEqual(node["marks"], [{"type": "link", "attrs": {"href": url}}])

    def test_no_links_no_bullet_list(self):
        doc = comment_adf("hello")
        self.assertEqual([n["type"] for n in doc["content"]], ["paragraph"])

    def test_footer_is_last_paragraph(self):
        doc = comment_adf("hello", ["https://example.com/a"], proposal_footer())
        self.assertEqual([n["type"] for n in doc["content"]], ["paragraph", "bulletList", "paragraph"])
        footer = doc["content"][-1]["content"][0]["text"]
        self.assertIn(APPROVE_LABEL, footer)
        self.assertIn(PROPOSED_LABEL, footer)
        self.assertFalse(has_dash(footer))


class HasDashTests(unittest.TestCase):
    def test_detects(self):
        self.assertTrue(has_dash("a " + EM + " b"))
        self.assertTrue(has_dash("a " + EN + " b"))
        self.assertFalse(has_dash("a - b, c: d"))
        self.assertFalse(has_dash(""))


if __name__ == "__main__":
    unittest.main()
