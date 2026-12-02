"""Repository-owned development assignments for requests from STAMP Chat."""
import json
from pathlib import Path

POLICY = Path(__file__).resolve().parents[1] / "models" / "development-assignments.json"
SCOPE_PREFIX = "STAMP scoped development v1\n"
AREAS = {
    "engine": ("src/",),
    "api": ("api/",),
    "dashboard": ("dashboard/",),
    "validation": ("tests/", "browser-tests/", "scripts/"),
    "performance": (
        "dashboard/coding-agents.js", "src/stamp_fast_chat.py",
        ".github/workflows/local-coding-model.yml", "tests/test_stamp_fast_chat.py",
    ),
    "project": (
        "src/", "api/", "dashboard/", "docs/", "tests/", "browser-tests/", "scripts/",
        "README.md", "requirements.txt",
    ),
}
PROTECTED = {
    "src/stamp_development_policy.py",
    "src/coding_agent_actions.py",
    "src/coding_agent_gateway.py",
    "src/coding_agent_worker.py",
    "src/stamp_github_management.py",
    "src/stamp_github_discovery.py",
}


def assigned_agent(area):
    if not isinstance(area, str) or area not in AREAS:
        raise ValueError("Unknown development area")
    assignments = json.loads(POLICY.read_text(encoding="utf-8"))
    return assignments[area]


def accepts_path(area, path):
    return path not in PROTECTED and any(
        path.startswith(rule) if rule.endswith("/") else path == rule for rule in AREAS[area]
    )
