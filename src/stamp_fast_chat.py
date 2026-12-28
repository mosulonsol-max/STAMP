"""Optional hosted Qwen inference for authenticated STAMP chat."""
import json
import os
from urllib.request import Request


def try_fast_chat(client, prompt):
    # Optional AQIC mode for the already authenticated backend; never leak a key to the browser.
    if os.getenv("STAMP_FAST_CHAT") == "aqic":
        from .stamp_aqic_bridge import ask_aqic, AQICUnavailable
        try:
            messages = json.loads(prompt)
            question = next(m["content"] for m in reversed(messages) if m.get("role") == "user")
            if not isinstance(question, str):
                raise ValueError("unsupported message")
            return ask_aqic(question, "ALL")["answer"] + "\n\n[AQIC: advisory; no external action executed.]"
        except (AQICUnavailable, ValueError, TypeError, KeyError, StopIteration):
            return "تعذر الاتصال بالعقل المركزي AQIC. لم ينفذ أي إجراء خارجي."
    if os.getenv("STAMP_FAST_CHAT") != "vercel":
        return None
    token = os.getenv("VERCEL_OIDC_TOKEN")
    if not token:
        return None
    messages = json.loads(prompt)
    messages[0]["content"] += (
        " Answer general questions directly and concisely. Call use_project_worker for any request "
        "that needs file access, code edits, execution, GitHub research, or live data. "
        "Do not pretend to have performed work."
    )
    payload = {
        "model": "alibaba/qwen3-32b",
        "messages": messages,
        "max_tokens": 384,
        "reasoning_effort": "none",
        "tools": [{"type": "function", "function": {
            "name": "use_project_worker",
            "description": "Hand off project access, code execution, or live-data requests to STAMP.",
            "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
        }}],
    }
    request = Request(
        "https://ai-gateway.vercel.sh/v1/chat/completions",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "Authorization": "Bearer " + token},
    )
    try:
        with client.open(request, timeout=8) as response:
            choice = json.loads(response.read(131072))["choices"][0]
        message = choice["message"]
        reply = message.get("content")
        if not message.get("tool_calls") and isinstance(reply, str) and reply.strip():
            return reply.strip() + ("\n\n[بلغ الرد حد الطول. يمكنك طلب المتابعة.]" if choice.get("finish_reason") == "length" else "")
    except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError):
        pass
    return None
