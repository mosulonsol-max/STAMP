"""Bounded discovery of public dependencies for STAMP development work."""
import base64
import json
import re
from urllib.error import HTTPError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

GITHUB_API = "https://api.github.com"
REPOSITORY = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_.-]{1,100}")


def github_json(path):
    request = Request(GITHUB_API + path, headers={
        "Accept": "application/vnd.github+json", "User-Agent": "STAMP-NEXUS",
    })
    with urlopen(request, timeout=6) as response:
        return json.loads(response.read(1048576))


def repository_summary(row):
    return {
        "repository": row["full_name"],
        "url": row["html_url"],
        "description": (row.get("description") or "")[:220],
        "language": row.get("language"),
        "license": (row.get("license") or {}).get("spdx_id"),
        "stars": row.get("stargazers_count"),
        "pushed_at": row.get("pushed_at"),
        "archived": row.get("archived"),
    }


def search_public_projects(query):
    if not isinstance(query, str) or not 2 <= len(query.strip()) <= 160:
        return {"state": "invalid_query"}
    params = urlencode({"q": query.strip() + " is:public", "per_page": 5})
    try:
        result = github_json("/search/repositories?" + params)
        return {
            "state": "ok", "total": result["total_count"],
            "incomplete": result.get("incomplete_results", False),
            "projects": [repository_summary(row) for row in result["items"]],
        }
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {"state": "github_unavailable"}


def inspect_public_project(repository):
    if not isinstance(repository, str) or not REPOSITORY.fullmatch(repository) or repository.split("/")[1] in (".", ".."):
        return {"state": "invalid_repository"}
    path = "/repos/" + repository
    try:
        row = github_json(path)
        if row.get("private") or row["full_name"].lower() != repository.lower():
            return {"state": "repository_changed"}
        branch = quote(row["default_branch"], safe="")
        sha = github_json(f"{path}/commits/{branch}")["sha"]
        if not re.fullmatch(r"[a-f0-9]{40}", sha):
            return {"state": "invalid_revision"}
        result = {"state": "ok", **repository_summary(row), "revision": sha}
        try:
            readme = github_json(f"{path}/readme?ref={sha}")
            if readme.get("encoding") == "base64":
                result["readme_excerpt"] = base64.b64decode(readme["content"]).decode("utf-8", errors="replace")[:2800]
        except HTTPError as error:
            if error.code != 404:
                raise
        return result
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {"state": "github_unavailable"}
