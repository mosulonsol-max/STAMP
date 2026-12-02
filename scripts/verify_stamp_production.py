"""Verify the exact revision of an autonomous STAMP release without deploy credentials."""
import json
import os
import re
import subprocess
import time
from urllib.error import URLError
from urllib.request import urlopen

from .smoke_production import HOST, main as smoke


def merge_revision(repo, number):
    result = subprocess.check_output(["gh", "api", f"repos/{repo}/pulls/{number}"], timeout=10)
    pull = json.loads(result)
    return pull.get("merge_commit_sha") if pull.get("merged") is True else None


def live_revision():
    with urlopen(HOST + "/healthz", timeout=10) as response:
        return response.headers.get("X-Stamp-Revision") if response.status == 200 else None


def main():
    repo, number = os.environ["GITHUB_REPOSITORY"], os.environ["STAMP_PULL"]
    if repo.lower() != "mosulonsol-max/stamp" or not re.fullmatch(r"[1-9][0-9]{0,8}", number):
        raise ValueError("Expected a STAMP pull request number")
    deadline = time.monotonic() + 600
    expected = None
    while time.monotonic() < deadline:
        try:
            expected = expected or merge_revision(repo, number)
            if expected and live_revision() == expected:
                print(f"Verified STAMP production revision {expected} for pull request {number}")
                return smoke()
        except (OSError, URLError, ValueError, subprocess.SubprocessError):
            pass
        time.sleep(15)
    print(f"Production verification stopped for pull request {number}. Merge revision: {expected or 'not merged'}.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
