"""Repository operations available to the authenticated STAMP dashboard."""
import base64
import hashlib
import json
import re
from urllib.parse import quote
from urllib.error import HTTPError
from urllib.request import Request, build_opener

try:
    from .stamp_development_policy import accepts_path
    from .stamp_github_discovery import inspect_public_project
except ImportError:
    from stamp_development_policy import accepts_path
    from stamp_github_discovery import inspect_public_project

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


def add_file(payload, api):
    path, content = payload.get("path"), payload.get("content")
    if (not isinstance(path, str) or not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.\-/]{0,199}", path)
            or any(part in ("", ".", "..") or part.startswith(".") for part in path.split("/"))
            or not accepts_path("project", path) or not isinstance(content, str) or not content.strip()
            or len(content.encode()) > 16000):
        return 400, {"error": "اختر مسار ملف جديد ضمن مجال المشروع وأرسل محتواه النصي."}
    default = api("")["default_branch"]
    base = api("/git/ref/heads/" + quote(default, safe=""))["object"]["sha"]
    encoded_path = quote(path, safe="/")
    try:
        api(f"/contents/{encoded_path}?ref={quote(default, safe='')}")
    except HTTPError as error:
        if error.code != 404:
            raise
    else:
        return 409, {"error": "الملف موجود بالفعل في الفرع الرئيسي."}
    digest = hashlib.sha256((base + "\0" + path + "\0" + content).encode()).hexdigest()[:20]
    branch = "stamp-chat/add-" + digest
    owner = REPOSITORY.split("/")[0]
    query = f"/pulls?state=open&head={quote(owner + ':' + branch, safe='')}"
    existing = api(query)
    if existing:
        pull = existing[0]
    else:
        try:
            api("/git/refs", {"ref": "refs/heads/" + branch, "sha": base})
        except HTTPError as error:
            if error.code != 422:
                raise
            api("/git/ref/heads/" + quote(branch, safe=""))
        try:
            prior = api(f"/contents/{encoded_path}?ref={quote(branch, safe='')}")
        except HTTPError as error:
            if error.code != 404:
                raise
            api(f"/contents/{encoded_path}", {
                "message": "Add " + path, "branch": branch,
                "content": base64.b64encode(content.encode()).decode(),
            }, method="PUT")
        else:
            if base64.b64decode(prior["content"]) != content.encode():
                return 409, {"error": "يوجد محتوى مختلف في فرع الإضافة."}
        try:
            pull = api("/pulls", {"title": "Add " + path, "head": branch, "base": default})
        except HTTPError as error:
            if error.code != 422:
                raise
            existing = api(query)
            if not existing:
                raise
            pull = existing[0]
    return 200, {"state": "completed", "reply": f"الملف {path} جاهز في طلب الدمج #{pull['number']}.\n{pull['html_url']}"}


def auto_merge(payload, api):
    number = payload.get("number")
    if type(number) is not int or not 0 < number < 100000000:
        return 400, {"error": "أرسل رقم طلب دمج صحيحاً."}
    repo = api("")
    if not repo.get("allow_auto_merge"):
        return 409, {"error": "خيار Allow auto-merge غير مفعّل في إعدادات مستودع STAMP."}
    pull = api(f"/pulls/{number}")
    if (pull["state"] != "open" or pull.get("draft") or pull["base"]["ref"] != repo["default_branch"]
            or (pull["head"].get("repo") or {}).get("full_name") != REPOSITORY):
        return 409, {"error": "الدمج التلقائي متاح لطلب مفتوح وجاهز من فرع داخل STAMP إلى الفرع الرئيسي."}
    if not pull.get("auto_merge"):
        method = next((m for m in ("squash", "merge_commit", "rebase") if repo.get(f"allow_{m}_merge" if m != "merge_commit" else "allow_merge_commit")), None)
        if not method:
            return 409, {"error": "لا توجد طريقة دمج مفعّلة للمستودع."}
        result = api("/graphql", {
            "query": "mutation($input: EnablePullRequestAutoMergeInput!) { enablePullRequestAutoMerge(input: $input) { pullRequest { autoMergeRequest { enabledAt } } } }",
            "variables": {"input": {"pullRequestId": pull["node_id"], "expectedHeadOid": pull["head"]["sha"],
                                    "mergeMethod": "MERGE" if method == "merge_commit" else method.upper()}},
        })
        if result.get("errors") or not result.get("data", {}).get("enablePullRequestAutoMerge", {}).get("pullRequest", {}).get("autoMergeRequest"):
            return 409, {"error": "لم يفعّل GitHub الدمج التلقائي. تحقق من شروط الفرع وصلاحية الكتابة وحالة الطلب."}
    return 200, {"state": "completed", "reply": f"الدمج التلقائي مفعّل لطلب #{number}. يتولى GitHub الدمج عند استيفاء شروط الفرع.\n{pull['html_url']}"}


def fork_public_repository(repository, account_api):
    if account_api is None:
        return 503, {"error": "خدمة إنشاء نسخة GitHub غير متاحة."}
    source = inspect_public_project(repository)
    if source.get("state") != "ok":
        return 400, {"error": "لم أتمكن من التحقق من المستودع العام. اكتب الاسم بصيغة owner/repo."}
    if source.get("license") not in {"MIT", "BSD-2-Clause", "BSD-3-Clause", "ISC", "Apache-2.0"}:
        return 409, {"error": "ترخيص المستودع يحتاج مراجعة قبل استخدام كوده في STAMP."}
    upstream = source["repository"]
    owner = REPOSITORY.split("/", 1)[0]
    if upstream.split("/", 1)[0].casefold() == owner.casefold():
        return 409, {"error": "المستودع موجود بالفعل في حساب المشروع."}
    target = owner + "/" + upstream.split("/", 1)[1]
    try:
        identity = account_api("/user")
        if str(identity.get("login", "")).casefold() != owner.casefold():
            return 403, {"error": "بيانات اعتماد GitHub الحالية لا تتبع حساب STAMP."}
        try:
            existing = account_api("/repos/" + target)
        except HTTPError as error:
            if error.code != 404:
                raise
            existing = None
        if existing is not None:
            if str((existing.get("parent") or {}).get("full_name", "")).casefold() == upstream.casefold():
                return 200, {"state": "completed", "reply": f"نسخة Fork موجودة بالفعل.\nhttps://github.com/{target}"}
            return 409, {"error": "اسم المستودع محجوز في حساب STAMP لمشروع آخر."}
        result = account_api("/repos/" + upstream + "/forks", {"default_branch_only": True})
        if str(result.get("full_name", "")).casefold() != target.casefold():
            raise ValueError("Unexpected fork destination")
        return 200, {"state": "accepted", "reply": f"قبل GitHub طلب إنشاء النسخة. قد تستغرق تهيئتها بعض الوقت.\nhttps://github.com/{target}"}
    except HTTPError as error:
        if error.code in (401, 403, 404):
            return 403, {"error": "لم يسمح GitHub بإنشاء نسخة في الحساب باستخدام بيانات الاعتماد الحالية."}
        return 503, {"error": "تعذّر تأكيد طلب النسخ. راجع المستودع المستهدف قبل إعادة الإرسال."}
    except (OSError, ValueError, TypeError, AttributeError):
        return 503, {"error": "تعذّر تأكيد طلب النسخ. راجع المستودع المستهدف قبل إعادة الإرسال."}


def manage_repository(payload, api, *, account_api=None):
    if not isinstance(payload, dict) or set(payload) - {"action", "title", "path", "content", "number", "repository"}:
        return 400, {"error": "طلب إدارة GitHub غير صالح."}
    action = payload.get("action")
    if action == "fork":
        return fork_public_repository(payload.get("repository"), account_api)
    if action in ("add_file", "auto_merge"):
        try:
            return (add_file if action == "add_file" else auto_merge)(payload, api)
        except HTTPError as error:
            if error.code in (401, 403):
                return 403, {"error": "رفض GitHub عملية الكتابة. تحقق من صلاحيات Contents وPull requests على STAMP."}
            return 503, {"error": "تعذّر تأكيد العملية. راجع الفروع وطلبات الدمج قبل إعادة المحاولة."}
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            return 503, {"error": "تعذّر تأكيد العملية. راجع الفروع وطلبات الدمج قبل إعادة المحاولة."}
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
