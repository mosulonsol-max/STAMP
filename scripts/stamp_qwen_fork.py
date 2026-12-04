"""Preserve a tested upstream adaptation in the owner's fork before STAMP merges it."""
import base64
import hashlib
import json
import os
import re
import subprocess
import time
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import HTTPRedirectHandler, Request, build_opener

from scripts.stamp_qwen_autonomous import NOTICE, PERMISSIVE, VENDOR
from src.stamp_github_management import REPOSITORY, fork_public_repository

SOURCE = re.compile(
    r"Source: https://github\.com/([A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_.-]{1,100})"
    r"/blob/([a-f0-9]{40})/([A-Za-z0-9_./-]{1,180}\.py)"
)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def request_github(token):
    client = build_opener(NoRedirect())

    def api(path, payload=None, *, method=None):
        request = Request(
            "https://api.github.com" + path,
            data=json.dumps(payload).encode() if payload is not None else None,
            method=method,
            headers={"Authorization": "Bearer " + token, "Content-Type": "application/json",
                     "Accept": "application/vnd.github+json"},
        )
        with client.open(request, timeout=12) as response:
            return json.loads(response.read(1_048_576))
    return api


def parse_notice(notice):
    lines = notice.splitlines()
    match = SOURCE.fullmatch(lines[2]) if len(lines) >= 5 else None
    if not match or not lines[4].startswith("License: "):
        raise ValueError("Expected a pinned GitHub source and license in the tested patch")
    upstream, revision, file_path = match.groups()
    license_id = lines[4].removeprefix("License: ")
    if license_id not in PERMISSIVE or any(part in ("", ".", "..") or part.startswith(".") for part in file_path.split("/")):
        raise ValueError("Upstream path or license is outside the automated import scope")
    return upstream, revision, file_path, license_id


def lookup(api, path):
    try:
        return api(path)
    except HTTPError as error:
        if error.code != 404:
            raise
        return None


def publish_fork(api, notice, tested):
    upstream, revision, file_path, license_id = parse_notice(notice)
    encoded = quote(file_path, safe="/")
    source = f"/repos/{upstream}"
    license_info = api(f"{source}/license?ref={revision}")
    if (license_info.get("license") or {}).get("spdx_id") != license_id:
        raise ValueError("Pinned upstream license does not match the tested notice")
    original = api(f"{source}/contents/{encoded}?ref={revision}")
    if original.get("type") != "file" or original.get("encoding") != "base64":
        raise ValueError("Pinned upstream file is unavailable")
    raw = base64.b64decode(original["content"])
    owner = REPOSITORY.split("/", 1)[0]
    target = f"{owner}/{upstream.split('/', 1)[1]}"
    status, _ = fork_public_repository(upstream, api)
    if status != 200:
        raise ValueError(f"GitHub fork was not authorized or available (status {status})")
    dest = f"/repos/{target}"
    for attempt in range(12):
        repo = lookup(api, dest)
        if repo and str((repo.get("parent") or {}).get("full_name", "")).casefold() == upstream.casefold():
            break
        if attempt < 11:
            time.sleep(5)
    else:
        raise TimeoutError("GitHub has not confirmed the fork's upstream")
    if raw == tested:
        return f"https://github.com/{target}"

    key = hashlib.sha256(revision.encode() + b"\0" + file_path.encode() + b"\0" + tested).hexdigest()[:20]
    branch = "stamp-qwen/" + key
    ref = f"{dest}/git/ref/heads/{quote(branch, safe='/')}"
    if lookup(api, ref) is None:
        try:
            api(f"{dest}/git/refs", {"ref": "refs/heads/" + branch, "sha": revision})
        except HTTPError as error:
            if error.code != 422 or lookup(api, ref) is None:
                raise
    contents = f"{dest}/contents/{encoded}"
    current = api(f"{contents}?ref={quote(branch, safe='')}")
    if base64.b64decode(current["content"]) != tested:
        if api(ref)["object"]["sha"] != revision or current.get("sha") != original.get("sha"):
            raise ValueError("Adaptation branch already contains a different change")
        api(contents, {"message": "Apply STAMP-tested adaptation",
                       "content": base64.b64encode(tested).decode(), "sha": current["sha"],
                       "branch": branch}, method="PUT")
    verified = api(f"{contents}?ref={quote(branch, safe='')}")
    if base64.b64decode(verified["content"]) != tested:
        raise ValueError("Forked adaptation does not match the tested STAMP bytes")
    return f"https://github.com/{target}/tree/{branch}"


def main():
    paths = subprocess.check_output(["git", "diff", "--cached", "--name-only", "-z"], text=True).split("\0")
    vendor = next((match for path in paths if (match := VENDOR.fullmatch(path))), None)
    if vendor is None:
        print("Patch has no upstream import; no fork required.")
        return
    token = os.getenv("STAMP_QWEN_FORK_TOKEN")
    if not token:
        raise SystemExit("Set the STAMP_QWEN_FORK_TOKEN Actions secret to enable automatic imports into STAMP.")
    notice = subprocess.check_output(["git", "show", ":" + NOTICE.format(vendor[1])], text=True)
    tested = subprocess.check_output(["git", "show", ":" + vendor[0]])
    print("Verified owner fork: " + publish_fork(request_github(token), notice, tested))


if __name__ == "__main__":
    main()
