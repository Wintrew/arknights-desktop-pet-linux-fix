"""Minimal text-only client for the official DashScope OpenAI-compatible endpoint."""
import json
import os
from pathlib import Path
import ssl
import sys
import urllib.error
import urllib.request


ENDPOINT = "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions"
DEFAULT_MODEL = "qwen-plus"


class QwenError(Exception):
    """A user-displayable error without provider bodies, prompts, or credentials."""

    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    # The credential belongs only to the exact HTTPS endpoint above.
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _tls_context():
    context = ssl.create_default_context()
    if sys.platform == "darwin" and not context.get_ca_certs() and Path("/etc/ssl/cert.pem").is_file():
        context.load_verify_locations("/etc/ssl/cert.pem")
    return context


def chat_json(system, payload, *, model=DEFAULT_MODEL, timeout=15, max_tokens=256):
    key = os.getenv("DASHSCOPE_API_KEY", "").strip()
    if not key:
        raise QwenError("请先配置 DASHSCOPE_API_KEY。", 401)
    body = {
        "model": model, "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
        ],
        "response_format": {"type": "json_object"}, "enable_thinking": False,
        "temperature": 0.3, "max_tokens": max_tokens,
    }
    request = urllib.request.Request(ENDPOINT, data=json.dumps(body).encode(), headers={
        "Content-Type": "application/json", "Authorization": "Bearer " + key,
    })
    try:
        opener = urllib.request.build_opener(_NoRedirect(), urllib.request.HTTPSHandler(context=_tls_context()))
        with opener.open(request, timeout=timeout) as response:
            raw = response.read(128 * 1024 + 1)
        if len(raw) > 128 * 1024:
            raise ValueError("response size")
        choice = json.loads(raw)["choices"][0]
        if choice.get("finish_reason") != "stop":
            raise ValueError("incomplete answer")
        result = json.loads(choice["message"]["content"])
        if not isinstance(result, dict):
            raise ValueError("not an object")
        return result
    except urllib.error.HTTPError as exc:
        status = exc.code
        exc.close()
        if status in (401, 403):
            raise QwenError("千问身份验证失败，请检查密钥和模型权限。", status) from None
        if status == 429:
            raise QwenError("千问服务已限流，请稍后重试。", status) from None
        raise QwenError(f"千问服务请求失败（HTTP {status}）。", status) from None
    except OSError:
        raise QwenError("暂时无法连接千问服务。") from None
    except (KeyError, IndexError, TypeError, ValueError):
        raise QwenError("千问返回了不完整或无效的 JSON。") from None
