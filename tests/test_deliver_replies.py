import contextlib
import copy
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/devflow-diff-fix-review-comments/scripts"))
import deliver_replies as delivery


class FakeAPI:
    def __init__(self):
        self.rows = [self.row(-2, None, "Discussion"), self.row(3, -2, "Nested comment")]
        self.posts = []
        self.outcome = "ok"
        self.stale = False

    @staticmethod
    def row(number, parent, text):
        return dict(id=number, parent=parent, text=text, author="me", status=None, draft=False)

    def comments(self):
        return copy.deepcopy(self.rows)

    def check_revision(self, manifest):
        if self.stale:
            raise delivery.DeliveryError("Revision changed")

    def post(self, target, body):
        self.posts.append(target)
        if self.outcome == "unconfirmed":
            return None
        number = 100 + len(self.posts)
        self.rows.append(self.row(number, target, body.decode()))
        if self.outcome == "interrupt":
            raise KeyboardInterrupt
        if self.outcome == "429 after write":
            return None
        return number


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.api = FakeAPI()
        self.manifest = root / "package.json"
        (root / "snapshot.json").write_text(json.dumps({"pr": 1, "comments": self.api.rows}))
        (root / "reply.md").write_bytes("Да. Исправлено.\n".encode())
        self.manifest.write_text(json.dumps({
            "pr": 1, "author": "me", "head": "head", "diff_set": 4, "diff_set_status": "draft",
            "snapshot": "snapshot.json", "replies": [
                {"target": 3, "file": "reply.md"}, {"target": -2, "file": "reply.md"}]}))

    def send(self):
        with contextlib.redirect_stdout(io.StringIO()):
            delivery.deliver(self.manifest, json.loads(self.manifest.read_text()), self.api)

    def test_crash_after_write_resumes_identical_text_in_two_threads(self):
        self.api.outcome = "interrupt"
        with self.assertRaises(KeyboardInterrupt):
            self.send()
        self.api.outcome = "ok"
        self.send()
        self.send()
        self.assertEqual(self.api.posts, [3, -2])
        receipts = json.loads(self.manifest.with_suffix(".delivery.json").read_text())["attempts"]
        self.assertEqual(receipts["3"]["reply_id"], 101)
        self.assertEqual(receipts["-2"]["reply_id"], 102)

    def test_ambiguous_http_error_with_public_reply(self):
        self.api.outcome = "429 after write"
        self.send()
        self.assertEqual(self.api.posts, [3, -2])

    def test_missing_public_confirmation_never_reposts(self):
        self.api.outcome = "unconfirmed"
        for _ in range(2):
            with self.assertRaises(delivery.DeliveryError):
                self.send()
        self.assertEqual(self.api.posts, [3])

    def test_new_message_in_later_target_blocks_package(self):
        self.api.rows.append(self.api.row(99, -2, "Changed requirement"))
        with self.assertRaises(delivery.DeliveryError):
            self.send()
        self.assertEqual(self.api.posts, [])

    def test_existing_confirmed_reply_in_baseline_requires_reconciliation(self):
        row = self.api.row(99, 3, "Да. Исправлено.\n")
        self.api.rows.append(row)
        (self.manifest.parent / "snapshot.json").write_text(json.dumps({"pr": 1, "comments": self.api.rows}))
        with self.assertRaises(delivery.DeliveryError):
            self.send()
        self.assertEqual(self.api.posts, [])

    def test_changed_reply_file_after_interruption_blocks_resume(self):
        self.api.outcome = "interrupt"
        with self.assertRaises(KeyboardInterrupt):
            self.send()
        (self.manifest.parent / "reply.md").write_text("Да. Новый ответ.")
        with self.assertRaisesRegex(delivery.DeliveryError, "Package changed"):
            self.send()
        self.assertEqual(self.api.posts, [3])

    def test_draft_wrong_author_or_other_target_is_not_confirmation(self):
        for override in ({"draft": True}, {"author": "someone"}, {"parent": -2}):
            self.api.outcome = "unconfirmed"
            with self.assertRaises(delivery.DeliveryError):
                self.send()
            candidate = self.api.row(99, 3, "Да. Исправлено.\n")
            self.api.rows.append(candidate | override)
            with self.assertRaises(delivery.DeliveryError):
                self.send()
            self.api.rows.pop()
        self.assertEqual(self.api.posts, [3])
