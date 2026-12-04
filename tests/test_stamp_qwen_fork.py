import base64
import unittest
from unittest.mock import patch

from scripts.stamp_qwen_fork import parse_notice, publish_fork

REVISION = "a" * 40
NOTICE = f"# owner/code\n\nSource: https://github.com/owner/code/blob/{REVISION}/model.py\n\nLicense: MIT\n"


class QwenForkTests(unittest.TestCase):
    def test_rejects_sensitive_or_unpinned_paths(self):
        for notice in (NOTICE.replace("model.py", ".github/workflow.py"),
                       NOTICE.replace(REVISION, "main"),
                       NOTICE.replace("MIT", "UNKNOWN")):
            with self.subTest(notice=notice), self.assertRaises(ValueError):
                parse_notice(notice)

    @patch("scripts.stamp_qwen_fork.fork_public_repository", return_value=(200, {}))
    def test_fork_branch_receives_exact_tested_file(self, fork):
        original = b"VALUE = 1\n"
        tested = b"VALUE = 2\n"
        state = {"branch": False, "updated": False}

        def api(path, body=None, *, method=None):
            if "/license?" in path:
                return {"license": {"spdx_id": "MIT"}}
            if path.startswith("/repos/owner/code/contents/"):
                return {"type": "file", "encoding": "base64", "content": base64.b64encode(original), "sha": "old"}
            if path == "/repos/mosulonsol-max/code":
                return {"parent": {"full_name": "owner/code"}}
            if path.endswith("/git/refs"):
                self.assertEqual(body["sha"], REVISION)
                state["branch"] = True
                return {}
            if "/git/ref/heads/" in path:
                return {"object": {"sha": REVISION}} if state["branch"] else None
            if method == "PUT":
                self.assertEqual(base64.b64decode(body["content"]), tested)
                self.assertTrue(body["branch"].startswith("stamp-qwen/"))
                state["updated"] = True
                return {}
            return {"content": base64.b64encode(tested if state["updated"] else original), "sha": "old"}

        fork_url = publish_fork(api, NOTICE, tested)
        self.assertTrue(state["updated"])
        self.assertTrue(fork_url.startswith("https://github.com/mosulonsol-max/code/tree/stamp-qwen/"))
        fork.assert_called_once_with("owner/code", api)
        self.assertEqual(publish_fork(api, NOTICE, tested), fork_url)
