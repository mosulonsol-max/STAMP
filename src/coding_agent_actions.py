"""Dispatch and read private coding tasks carried by public GitHub Actions runs."""
import io
import json
import os
import re
import zipfile
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, build_opener

try:
    from .coding_agent_worker import TOOLS, load_job
    from .stamp_development_policy import SCOPE_PREFIX, assigned_agent
    from .stamp_fast_chat import try_fast_chat
    from .stamp_github_management import REPO_API, manage_repository
except ImportError:
    from coding_agent_worker import TOOLS, load_job
    from stamp_development_policy import SCOPE_PREFIX, assigned_agent
    from stamp_fast_chat import try_fast_chat
    from stamp_github_management import REPO_API, manage_repository

WORKFLOW = "local-coding-model.yml"


def dispatch_or_poll(suffix, body, no_redirect, *, include_step=False):
    token = os.getenv("STAMP_AGENT_ACTIONS_TOKEN", "")
    key = os.getenv("STAMP_AGENT_ACTIONS_KEY", "")
    if not token or not key:
        return 503, {"error": "GitHub Actions coding is awaiting private credentials."}
    try:
        from cryptography.fernet import Fernet, InvalidToken
    except ImportError:
        return 503, {"error": "GitHub Actions encryption is unavailable on this deployment."}
    try:
        cipher = Fernet(key.encode())
    except ValueError:
        return 503, {"error": "GitHub Actions coding has an invalid encryption key."}

    client = build_opener(no_redirect)
    headers = {
        "Authorization": "Bearer " + token,
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2026-03-10",
        "Content-Type": "application/json",
    }

    def github_request(endpoint, payload=None, *, method=None):
        data = json.dumps(payload).encode() if payload is not None else None
        with client.open(Request(endpoint, data=data, headers=headers, method=method), timeout=8) as response:
            return json.loads(response.read(262144))

    def api(path, payload=None, *, method=None):
        endpoint = "https://api.github.com/graphql" if path == "/graphql" else REPO_API + path
        return github_request(endpoint, payload, method=method)

    def account_api(path, payload=None):
        return github_request("https://api.github.com" + path, payload)

    if suffix == "/automation":
        try:
            runs = api("/actions/workflows/stamp-qwen-autonomous.yml/runs?branch=main&per_page=1")
            latest = runs["workflow_runs"]
            if not latest:
                return 200, {"state": "no_runs", "stages": {}}
            run = latest[0]
            run_id = int(run["id"])
            jobs = api(f"/actions/runs/{run_id}/jobs?per_page=30")["jobs"]
            stages = {}
            for job in jobs:
                name = job["name"].split(" / ", 1)[0]
                if name in ("plan", "validate", "publish", "verify_production"):
                    stages[name] = job.get("conclusion") or job.get("status")
            return 200, {"id": str(run_id), "state": run.get("conclusion") or run.get("status"),
                         "updated_at": run.get("updated_at"), "stages": stages}
        except (OSError, ValueError, KeyError, TypeError):
            return 503, {"error": "تعذّر قراءة سجل دورة Qwen."}

    if suffix == "/capabilities":
        return 200, {"agents": dict.fromkeys((*TOOLS, "qwen"), True)}

    if body is not None:
        try:
            payload = json.loads(body)
            if not isinstance(payload, dict):
                raise ValueError
            if suffix == "/github":
                return manage_repository(payload, api, account_api=account_api)
            area = payload.get("development_area")
            if area is not None:
                selected = assigned_agent(area)
                if selected not in TOOLS:
                    raise ValueError
                payload = {**payload, "agent": selected}
            agent, prompt = load_job(payload, allow_chat=True)
            latest = payload["history"][-1]["text"].strip()
            if agent == "qwen" and latest.split(maxsplit=1)[0].casefold() == "/aider":
                brief = latest[len("/aider"):].strip()
                agent, prompt = load_job({"agent": "aider", "history": [{"role": "user", "text": brief}]})
            elif agent == "qwen" and latest.casefold() in ("/lab", "/river", "/mlflow"):
                agent, prompt = "forecast_lab", "forecast lab replay"
            if agent == "qwen" and not payload.get("context"):
                reply = try_fast_chat(client, prompt)
                if reply:
                    return 200, {"state": "completed", "reply": reply}
            if area is not None:
                prompt = SCOPE_PREFIX + json.dumps({"area": area, "prompt": prompt})
            encrypted = cipher.encrypt(prompt.encode()).decode()
            if len(encrypted) > 64000:
                raise ValueError
        except (ValueError, OSError, KeyError):
            return 400, {"error": "Conversation is invalid or too large."}
        try:
            result = api(f"/actions/workflows/{WORKFLOW}/dispatches", {
                "ref": "main", "inputs": {"client": agent, "sealed_prompt": encrypted},
            })
            return 202, {"id": str(int(result["workflow_run_id"]))}
        except (OSError, ValueError, KeyError, TypeError):
            return 503, {"error": "GitHub Actions did not confirm the job. Check workflow access before retrying."}

    run_id = suffix.removeprefix("/jobs/")
    if not re.fullmatch(r"[1-9][0-9]{0,19}", run_id):
        return 404, {"error": "Unknown GitHub Actions job."}
    try:
        run = api(f"/actions/runs/{run_id}")
    except HTTPError as error:
        if error.code == 404:
            return 404, {"code": "github_run_not_visible", "error": "GitHub Actions لم يعرض هذا الطلب بعد أو لم يعد الطلب متاحاً."}
        return 503, {"error": "GitHub Actions could not check the job status."}
    except (OSError, ValueError):
        return 503, {"error": "GitHub Actions could not check the job status."}
    try:
        if run.get("path") != f".github/workflows/{WORKFLOW}" or run.get("event") != "workflow_dispatch":
            return 404, {"error": "Unknown GitHub Actions coding job."}
        if run["status"] != "completed":
            phase = "working" if run["status"] == "in_progress" else "queued"
            if phase == "working" and include_step:
                try:
                    jobs = api(f"/actions/runs/{run_id}/jobs?per_page=10")["jobs"]
                    active = next(
                        (step["name"] for job in jobs for step in job.get("steps", [])
                         if step.get("status") == "in_progress"), "",
                    )
                    phase = {
                        "Set up job": "preparing",
                        "Prepare Ollama and model weights in parallel": "preparing",
                        "Install Ollama and start the local API": "preparing",
                        "Load the STAMP model weights": "loading_model",
                        "Open the encrypted request": "opening_request",
                        "Interpret the conversation with Qwen3": "interpreting",
                        "Reply directly with Qwen3": "interpreting",
                        "Install agent and configure local Ollama provider": "preparing_agent",
                        "Run the selected agent": "editing",
                        "Seal the result before upload": "returning",
                        "Upload encrypted reply": "returning",
                    }.get(active, phase)
                except (OSError, ValueError, KeyError, TypeError):
                    pass
            return 200, {"state": "running", "phase": phase}
        available = api(f"/actions/runs/{run_id}/artifacts?per_page=10")["artifacts"]
        artifact = next((item for item in available if item["name"] == "stamp-private-reply" and not item["expired"]), None)
        if artifact is None:
            conclusion = run.get("conclusion") or "unknown"
            return 200, {
                "state": "failed",
                "reply": f"GitHub Actions run {run_id} ended ({conclusion}) without publishing a reply.",
            }
        try:
            with client.open(Request(f"{REPO_API}/actions/artifacts/{int(artifact['id'])}/zip", headers=headers), timeout=8):
                raise ValueError("Expected a signed download redirect")
        except HTTPError as error:
            if error.code != 302:
                raise
            location = error.headers["Location"]
            if urlsplit(location).scheme != "https":
                raise ValueError("Expected an HTTPS download")
        # Never forward GitHub credentials to artifact storage.
        with client.open(location, timeout=8) as response:
            archive = response.read(2097153)
        if len(archive) > 2097152:
            raise ValueError("Archive exceeds limit")
        with zipfile.ZipFile(io.BytesIO(archive)) as zipped:
            if zipped.getinfo("stamp-agent-reply.enc").file_size > 262144:
                raise ValueError("Reply exceeds limit")
            envelope = zipped.read("stamp-agent-reply.enc")
        result = json.loads(cipher.decrypt(envelope))
        if result.get("run_id") != run_id:
            raise ValueError("Reply belongs to a different job")
        return 200, {"state": result["state"], "reply": result["reply"]}
    except (OSError, ValueError, KeyError, InvalidToken, zipfile.BadZipFile):
        return 503, {"error": "GitHub Actions could not return the encrypted result."}
