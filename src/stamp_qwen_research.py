"""Research and recorded operational evidence for STAMP's Qwen coordinator."""
import json
import subprocess

SOURCE_PATHS = (
    "src/", "api/", "dashboard/", "docs/", "tests/", "browser-tests/",
    "scripts/", "models/", ".github/workflows/", "README.md", "vercel.json", "render.yaml",
)
EVIDENCE = {
    "workflow": ("workflow_health.json", (
        "timestamp_utc", "run_id", "steps", "pipeline_passed", "production_smoke_passed", "production_smoke_outcome",
    )),
    "operations": ("operations.json", ("checked_utc", "sources", "incidents", "scan")),
    "forecasts": ("forecast_scorecard.json", (
        "generated_at_utc", "forecasts_total", "pending_total", "evaluated_total",
        "evaluation_coverage", "live_evaluation_coverage", "reliability_warning",
    )),
}


def search_project(query):
    if not isinstance(query, str) or not 2 <= len(query.strip()) <= 120 or any(c in query for c in "\0\r\n"):
        return {"state": "invalid_query"}
    try:
        result = subprocess.run(
            ["git", "grep", "-inIF", "-m", "2", "-e", query.strip(), "HEAD", "--", *SOURCE_PATHS],
            capture_output=True, text=True, errors="replace", timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return {"state": "unavailable"}
    if result.returncode not in (0, 1):
        return {"state": "unavailable"}
    return {"state": "ok", "matches": [line[:240] for line in result.stdout.splitlines()[:14]]}


def read_evidence(topic):
    if not isinstance(topic, str) or topic not in EVIDENCE:
        return {"state": "invalid_topic"}
    filename, keys = EVIDENCE[topic]
    path = f"data/{filename}"
    try:
        raw = subprocess.check_output(["git", "show", f"HEAD:{path}"], stderr=subprocess.DEVNULL, timeout=5)
        value = json.loads(raw)
        if not isinstance(value, dict):
            raise ValueError("Invalid evidence")
    except (OSError, ValueError, subprocess.SubprocessError):
        return {"state": "unavailable", "source": path}
    evidence = {key: value[key] for key in keys if key in value}
    if topic == "operations" and isinstance(evidence.get("incidents"), list):
        evidence["incidents"] = evidence["incidents"][:4]
    return {"state": "recorded_snapshot", "source": path, "evidence": evidence}
