"""Forward authenticated dashboard requests to the dedicated coding worker."""
import json
import os
import re
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

try:
    from .coding_agent_actions import dispatch_or_poll
except ImportError:
    from coding_agent_actions import dispatch_or_poll

PREFIX = "/api/coding-agents"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def respond(handler, status, payload):
    return handler.send(status, json.dumps(payload).encode(), "application/json; charset=utf-8")


def forward(handler, path, post=False):
    suffix = path.removeprefix(PREFIX)
    if post and suffix in ("/jobs", "/github"):
        if (handler.headers.get("Sec-Fetch-Site") not in (None, "same-origin")
                or handler.headers.get("Content-Type") != "application/json"):
            return respond(handler, 403, {"error": "Same-origin JSON is required."})
        try:
            length = int(handler.headers.get("Content-Length", "0"))
            if not 0 < length <= 131072:
                raise ValueError
            body = handler.rfile.read(length)
        except ValueError:
            return respond(handler, 400, {"error": "Invalid request size."})
    elif not post and (suffix in ("/capabilities", "/automation") or re.fullmatch(r"/jobs/(?:[a-f0-9]{32}|[1-9][0-9]{0,19})", suffix)):
        body = None
    else:
        return respond(handler, 404, {"error": "Unknown agent endpoint."})

    url = os.getenv("STAMP_AGENT_WORKER_URL", "").rstrip("/")
    if not url or suffix in ("/github", "/automation"):
        return respond(handler, *dispatch_or_poll(
            suffix, body, NoRedirect,
            include_step=handler.headers.get("X-Stamp-Job-Detail") == "1",
        ))
    token = os.getenv("STAMP_AGENT_WORKER_TOKEN", "")
    try:
        address = urlsplit(url)
        if (not token or not address.hostname or address.username or address.password
                or address.path or address.query or address.fragment or
                (address.scheme != "https" and not
                 (address.scheme == "http" and address.hostname in ("localhost", "127.0.0.1")))):
            raise ValueError
        request = Request(url + suffix, data=body, headers={
            "Authorization": "Bearer " + token,
            "Content-Type": "application/json",
        })
        with build_opener(NoRedirect()).open(request, timeout=8) as response:
            return respond(handler, response.status, json.loads(response.read(180000)))
    except HTTPError as error:
        if error.code in (400, 404, 409, 503):
            try:
                return respond(handler, error.code, json.loads(error.read(4096)))
            except (ValueError, UnicodeError):
                pass
    except (OSError, ValueError):
        pass
    return respond(handler, 503, {"error": "Coding worker is unavailable or is not configured."})
