import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError

from scripts.stamp_qwen_autonomous import discover_candidates
from src.stamp_github_management import manage_repository


class UpstreamResearchTests(unittest.TestCase):
    @patch("scripts.stamp_qwen_autonomous.inspect_public_project")
    @patch("scripts.stamp_qwen_autonomous.search_public_projects")
    def test_records_only_pinned_licensed_candidates(self, search, inspect):
        search.return_value = {"state": "ok", "projects": [
            {"repository": "example/good", "license": "MIT"},
            {"repository": "example/unknown-license", "license": None},
        ]}
        inspect.return_value = {"state": "ok", "repository": "example/good", "license": "MIT",
                                "revision": "a" * 40, "readme_excerpt": "untrusted text"}
        report = discover_candidates("1")
        self.assertEqual(report["candidates"], [{
            "repository": "example/good", "license": "MIT", "revision": "a" * 40,
        }])
        inspect.assert_called_once_with("example/good")

    @patch("src.stamp_github_management.inspect_public_project")
    def test_fork_rejects_unknown_license_without_authenticated_requests(self, inspect):
        inspect.return_value = {"state": "ok", "repository": "example/code", "license": None}
        account = Mock()
        status, _ = manage_repository({"action": "fork", "repository": "example/code"},
                                      Mock(), account_api=account)
        self.assertEqual(status, 409)
        account.assert_not_called()

    @patch("src.stamp_github_management.inspect_public_project")
    def test_fork_checks_destination_and_reports_accepted(self, inspect):
        inspect.return_value = {"state": "ok", "repository": "example/code", "license": "MIT"}
        account = Mock(side_effect=[
            {"login": "mosulonsol-max"},
            HTTPError("", 404, "missing", None, None),
            {"full_name": "mosulonsol-max/code"},
        ])
        status, result = manage_repository({"action": "fork", "repository": "example/code"},
                                           Mock(), account_api=account)
        self.assertEqual((status, result["state"]), (200, "accepted"))
        account.assert_called_with("/repos/example/code/forks", {"default_branch_only": True})
