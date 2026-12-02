"""Repository operations available to the authenticated STAMP dashboard."""
import json
from urllib.error import HTTPError
from urllib.request import Request, build_opener

REPOSITORY = "mosulonsol-max/STAMP"
REPO_API = f"https://api.github.com/repos/{REPOSITORY}"
GITHUB_READS = {
    "repository": "",
    "branches": "/branches?per_page=8",
    "commits": "/commits?per_page=6",
    "pulls": "/pulls?state=open&per_page=8",
    "issues": "/issues?state=open&per_page=12",
}


def github_snapshot(api, topic):
    if not isinstance(topic, str) or topic not in GITHUB_READS:
        return {"state": "invalid_topic"}
    try:
        data = api(GITHUB_READS[topic])
        if topic == "repository":
            data = {key: data[key] for key in ("full_name", "default_branch", "visibility", "archived", "html_url") if key in data}
        elif topic == "branches":
            data = [{"name": row["name"], "protected": row["protected"], "sha": row["commit"]["sha"]} for row in data]
        elif topic == "commits":
            data = [{"sha": row["sha"], "url": row["html_url"],
                     "message": row["commit"]["message"].split("\n", 1)[0][:180],
                     "date": (row["commit"].get("committer") or {}).get("date")} for row in data]
        else:
            data = [{"number": row["number"], "title": row["title"][:180], "url": row["html_url"],
                     "updated_at": row["updated_at"]} for row in data if topic != "issues" or "pull_request" not in row][:8]
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return {"state": "unavailable", "repository": REPOSITORY}
    return {"state": "ok", "repository": REPOSITORY, "topic": topic, "records": data}


def public_github_snapshot(topic):
    def api(path):
        request = Request(REPO_API + path, headers={
            "Accept": "application/vnd.github+json", "User-Agent": "STAMP-NEXUS",
        })
        with build_opener().open(request, timeout=5) as response:
            return json.loads(response.read(1048576))
    return github_snapshot(api, topic)


def manage_repository(payload, api):
    if not isinstance(payload, dict) or set(payload) - {"action", "title"}:
        return 400, {"error": "طلب إدارة GitHub غير صالح."}
    action = payload.get("action")
    if action == "create_issue":
        title = payload.get("title")
        if not isinstance(title, str) or not 3 <= len(title.strip()) <= 160 or any(c in title for c in "\r\n"):
            return 400, {"error": "اكتب عنواناً للتذكرة من 3 إلى 160 حرفاً."}
        try:
            issue = api("/issues", {"title": title.strip()})
            return 200, {"state": "completed", "reply": f"أُنشئت تذكرة #{issue['number']} في {REPOSITORY}.\n{issue['html_url']}"}
        except HTTPError as error:
            if error.code in (401, 403, 404):
                return 403, {"error": "يتطلب إنشاء التذاكر صلاحية Issues: write على مستودع STAMP."}
            return 503, {"error": "تعذّر تأكيد إنشاء التذكرة من GitHub. راجع التذاكر قبل إعادة الإرسال."}
        except (OSError, ValueError, TypeError, KeyError):
            return 503, {"error": "تعذّر تأكيد إنشاء التذكرة من GitHub. راجع التذاكر قبل إعادة الإرسال."}
    result = github_snapshot(api, action)
    if result["state"] == "invalid_topic":
        return 400, {"error": "أمر GitHub غير معروف."}
    if result["state"] != "ok":
        return 503, {"error": "تعذّر جلب البيانات من GitHub."}
    records = result["records"]
    if isinstance(records, dict):
        lines = [f"{key}: {value}" for key, value in records.items()]
    elif action == "branches":
        lines = [f"{row['name']} · {row['sha'][:8]}" for row in records]
    elif action == "commits":
        lines = [f"{row['sha'][:8]} · {row['date']} · {row['message']}\n{row['url']}" for row in records]
    else:
        lines = [f"#{row['number']} · {row['title']}\n{row['url']}" for row in records]
    return 200, {"state": "completed", "reply": "\n".join([REPOSITORY, *lines]) if lines else f"{REPOSITORY} · لا توجد نتائج."}
