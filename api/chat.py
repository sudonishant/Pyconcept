"""Vercel Serverless Function — /api/chat (OpenRouter proxy for PyBot)."""
from http.server import BaseHTTPRequestHandler
import json
import os
import re
import urllib.error
import urllib.request


def _is_allowed_origin(origin: str) -> bool:
    if not origin:
        return False
    configured = [o.strip() for o in os.environ.get("ALLOWED_ORIGINS", "").split(",") if o.strip()]
    if configured:
        return origin in configured
    if origin == "https://pyconcept.neeshant.in":
        return True
    return bool(re.match(r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$", origin))


def get_openrouter_key() -> str:
    # Server-side key proxy is opt-in to prevent unauthenticated quota abuse on public hosting.
    if os.environ.get("PYCONCEPT_ALLOW_SERVER_CHAT_KEY", "") != "1":
        return ""
    return os.environ.get("OPENROUTER_API_KEY", "").strip()


class handler(BaseHTTPRequestHandler):
    def do_OPTIONS(self):
        self.send_response(200)
        self._cors()
        self.end_headers()

    def do_POST(self):
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self._json(400, {"error": "Invalid Content-Length"})
            return
        if length < 0 or length > 32768:
            self._json(413, {"error": "Request body too large"})
            return
        raw = self.rfile.read(length) if length > 0 else b"{}"
        try:
            body = json.loads(raw.decode("utf-8"))
        except Exception:
            self._json(400, {"error": "Invalid JSON"})
            return

        api_key = get_openrouter_key() or self.headers.get("X-OpenRouter-Key", "").strip()
        if not api_key:
            self._json(401, {"error": "OPENROUTER_API_KEY is not configured."})
            return

        topic = str(body.get("topic", "Python"))[:80]
        code = str(body.get("code") or "")[:1500]
        raw_messages = body.get("messages") or []
        safe_messages = [
            {"role": m["role"], "content": str(m.get("content", ""))[:1500]}
            for m in raw_messages[-8:]
            if isinstance(m, dict) and m.get("role") in ("user", "assistant")
        ]

        sys_prompt = (
            f"You are PyBot, a friendly, concise Python tutor inside PyConcept Explorer "
            f"(currently viewing: {topic}). "
            "Explain Sets (Venn diagrams, union, intersection, difference, subsets, power set, "
            "cardinality, intervals, Cartesian product) and Object-Oriented Programming "
            "(classes, blueprints, __init__, self, objects) clearly in plain English. "
            "Keep answers short, practical, and include small Python snippets when helpful."
        )
        if code.strip():
            sys_prompt += f"\n\nCurrent code in the user's editor:\n```python\n{code}\n```"

        req_payload = json.dumps({
            "model": body.get("model") or "google/gemini-2.0-flash-exp:free",
            "messages": [{"role": "system", "content": sys_prompt}, *safe_messages],
            "max_tokens": 420,
            "temperature": 0.6,
        }).encode("utf-8")

        req = urllib.request.Request(
            "https://openrouter.ai/api/v1/chat/completions",
            data=req_payload,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
                "HTTP-Referer": "https://pyconcept.neeshant.in/",
                "X-Title": "PyConcept Explorer",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=25) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                reply = data["choices"][0]["message"]["content"]
                self._json(200, {"reply": reply, "model": data.get("model", "openrouter")})
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="ignore")
            self._json(exc.code, {"error": f"OpenRouter HTTP {exc.code}: {err_body[:220]}"})
        except Exception:
            self._json(500, {"error": "Upstream AI service error."})

    def _cors(self):
        origin = self.headers.get("Origin", "")
        self.send_header("Vary", "Origin")
        if _is_allowed_origin(origin):
            self.send_header("Access-Control-Allow-Origin", origin)
        self.send_header("Access-Control-Allow-Methods", "POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-OpenRouter-Key")

    def _json(self, code: int, data: dict):
        out = json.dumps(data).encode("utf-8")
        self.send_response(code)
        self._cors()
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def log_message(self, format, *args):
        return
