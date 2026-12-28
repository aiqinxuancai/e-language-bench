"""Per-provider sampling. Persist only the requested answer and public metadata."""

from __future__ import annotations

import datetime
import http.client
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from contextlib import contextmanager
from pathlib import Path

from .api import (
    ApiResponse,
    GeminiGenerateContentClient,
    OpenAIChatClient,
    OpenAIResponsesClient,
)
from .runner import load_json, write_json
from .toolchain import digest

SYSTEM = """你正在参加易语言编程能力评测，独立解题。严格遵守题目交付格式，不加 Markdown 围栏。
使用经典易语言 5.95 易语言源码文本格式，.版本 2，正确缩进每个控制块，不用其他语言语法。
禁止读写文件、执行外部命令、联网、动态调用、访问内存地址、调用 DLL 或置入机器码。"""
BINDINGS = {
    "ds-key.txt": "https://api.deepseek.com",
    "glm-key.txt": "https://open.bigmodel.cn/api/paas/v4",
    "gemini-key.txt": "https://generativelanguage.googleapis.com",
    "minimax-key.txt": "https://api.minimax.cn/v1",
}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def usage_counts(raw):
    """Keep numeric counters only. Reasoning and cached tokens are subsets of totals."""
    gemini = raw.get("usageMetadata")
    if not isinstance(gemini, dict):
        gemini = {}
    result = {
        key: value
        for key, value in gemini.items()
        if key
        in (
            "promptTokenCount",
            "cachedContentTokenCount",
            "candidatesTokenCount",
            "thoughtsTokenCount",
            "totalTokenCount",
            "toolUsePromptTokenCount",
        )
        and type(value) is int
        and value >= 0
    }
    usage = raw.get("usage") or {}
    if not isinstance(usage, dict):
        return result

    def take(name, *values):
        for value in values:
            if type(value) is int and value >= 0:
                result[name] = value
                break

    def detail(group, key):
        data = usage.get(group)
        return data.get(key) if isinstance(data, dict) else None

    take("input_tokens", usage.get("input_tokens"), usage.get("prompt_tokens"))
    take("output_tokens", usage.get("output_tokens"), usage.get("completion_tokens"))
    take("total_tokens", usage.get("total_tokens"))
    take(
        "cached_tokens",
        usage.get("prompt_cache_hit_tokens"),
        detail("input_tokens_details", "cached_tokens"),
        detail("prompt_tokens_details", "cached_tokens"),
        usage.get("cached_tokens"),
    )
    take("cache_miss_tokens", usage.get("prompt_cache_miss_tokens"))
    take(
        "cache_write_tokens",
        detail("prompt_tokens_details", "cache_write_tokens"),
        detail("input_tokens_details", "cache_write_tokens"),
        usage.get("cache_write_tokens"),
        usage.get("cache_creation_input_tokens"),
    )
    take(
        "reasoning_tokens",
        detail("output_tokens_details", "reasoning_tokens"),
        detail("completion_tokens_details", "reasoning_tokens"),
        usage.get("reasoning_tokens"),
    )
    return result


def streamed(client, system, prompt):
    """Read long reasoning responses incrementally, never logging transport payloads."""
    gemini = isinstance(client, GeminiGenerateContentClient)
    headers = {"Content-Type": "application/json", "Accept": "text/event-stream"}
    if gemini:
        url = client.endpoint.replace(":generateContent", ":streamGenerateContent?alt=sse")
        headers["x-goog-api-key"] = client.api_key
        body = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {
                "maxOutputTokens": 16384,
                "thinkingConfig": {
                    "thinkingLevel": client.reasoning_effort.upper(),
                    "includeThoughts": True,
                },
            },
        }
    else:
        url = client.endpoint
        headers["Authorization"] = "Bearer " + client.api_key
        body = {
            "model": client.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
            "reasoning_effort": client.reasoning_effort,
            "stream": True,
        }
    req = urllib.request.Request(url, headers=headers, data=json.dumps(body, ensure_ascii=False).encode())
    start = time.monotonic()
    status = None
    for i in range(client.retry_count + 1):
        try:
            deadline = time.monotonic() + client.total_timeout_seconds
            parts = []
            observed = None
            finish = None
            usage = {}
            done = False
            with client._open(req) as stream:
                status = stream.status
                while line := stream.readline():
                    if time.monotonic() > deadline:
                        raise TimeoutError()
                    if not line.startswith(b"data:"):
                        continue
                    data = line[5:].strip()
                    if data == b"[DONE]":
                        done = True
                        break
                    obj = json.loads(data)
                    observed = obj.get("modelVersion") or obj.get("model") or observed
                    counters = obj.get("usageMetadata" if gemini else "usage")
                    if isinstance(counters, dict):
                        usage.update(counters)
                    if gemini:
                        parts.append(client._extract_gemini_content(obj))
                        finish = next(
                            (
                                c.get("finishReason")
                                for c in obj.get("candidates", [])
                                if c.get("finishReason")
                            ),
                            finish,
                        )
                        done |= bool(finish)
                    else:
                        for choice in obj.get("choices", []):
                            parts.append(choice.get("delta", {}).get("content") or "")
                            finish = choice.get("finish_reason") or finish
                            done |= bool(finish)
            if not done:
                raise OSError("incomplete event stream")
            return ApiResponse(
                True,
                status,
                "".join(parts),
                {
                    "model": observed,
                    "finishReason": finish,
                    ("usageMetadata" if gemini else "usage"): usage,
                },
                round((time.monotonic() - start) * 1000),
                i + 1,
            )
        except urllib.error.HTTPError as exc:
            status = exc.code
            exc.close()
            if status < 500 and status != 429:
                break
        except (OSError, ValueError, EOFError, http.client.HTTPException):
            status = None
        if i < client.retry_count:
            time.sleep(2**i)
    return ApiResponse(
        False,
        status,
        "",
        None,
        round((time.monotonic() - start) * 1000),
        i + 1,
        "transport",
    )


def resolve_route(root: Path, cfg):
    """Keep private endpoint bindings separate from public model labels."""
    if not cfg.get("route"):
        return cfg
    path = root / "config/local/routes.json"
    if not path.is_file():
        raise ValueError("Missing endpoint configuration in config/local/routes.json")
    route = load_json(path).get(cfg["route"], {})
    endpoint = route.get("base_url", "")
    key_file = route.get("key_file", "")
    url = urllib.parse.urlsplit(endpoint)
    # A route can have a dedicated credential even when several routes share a host.
    route_id = cfg["route"]
    if (
        url.scheme != "https"
        or not url.hostname
        or url.username is not None
        or url.query
        or url.fragment
        or not re.fullmatch(r"[A-Za-z0-9_-]+", route_id)
        or not re.fullmatch(rf"[A-Za-z0-9_-]+-(?:key|{re.escape(route_id)})\.txt", key_file)
        or key_file.lower() in BINDINGS
        or not route.get("provider")
    ):
        raise ValueError("Invalid local route configuration")
    return cfg | {
        "base_url": endpoint,
        "key_file": key_file,
        "provider": route["provider"],
    }


def client_for(root: Path, cfg):
    path = cfg.get("key_file")
    if cfg.get("route"):
        if not path or resolve_route(root, cfg) != cfg:
            raise ValueError("credential/endpoint mismatch")
    elif path and BINDINGS.get(path) != cfg["base_url"]:
        raise ValueError("credential/endpoint mismatch")
    if path:
        token = (root / ".temp" / path).read_text(encoding="utf-8-sig").strip()
    else:
        token = os.environ.get("ELANG_BENCH_API_KEY", "")
    if not token or any(char.isspace() for char in token):
        raise ValueError("missing API configuration")
    protocol = cfg["protocol"]
    cls = {
        "openai_chat": OpenAIChatClient,
        "openai_responses": OpenAIResponsesClient,
        "gemini_generate_content": GeminiGenerateContentClient,
    }[protocol]
    extra = {"streaming": True} if protocol == "openai_responses" else {}
    client = cls(
        base_url=cfg["base_url"],
        model=cfg["model"],
        api_key=token,
        reasoning_effort=cfg["reasoning_effort"],
        retry_count=cfg.get("retry_count", 2),
        first_byte_timeout_seconds=cfg.get("request_first_byte_timeout_seconds", 120),
        total_timeout_seconds=cfg.get("request_total_timeout_seconds", 300),
        **extra,
    )

    def request(req):
        if protocol == "gemini_generate_content":
            req.remove_header("Authorization")
        return urllib.request.build_opener(NoRedirect).open(req, timeout=client.first_byte_timeout_seconds)

    client._open = request
    return client


def sample_identity(cfg, task, index):
    return digest(
        [
            SYSTEM,
            task.prompt(),
            index,
            cfg["model"],
            cfg["reasoning_effort"],
            cfg["base_url"],
            cfg["protocol"],
        ]
    )


def cached_response(path, cfg, task, index):
    if not path.exists():
        return None
    item = load_json(path)
    if item.get("identity") != sample_identity(cfg, task, index):
        raise ValueError("prompt or sampling settings changed, choose another run id")
    return item


@contextmanager
def response_lock(output):
    """Serialize overlapping retries in different workers and processes."""
    import errno

    directory = output.parent / ".locks"
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / (output.stem + ".lock")).open("a+b") as lock:
        if os.name == "nt":
            import msvcrt

            lock.seek(0)
            while True:
                try:
                    msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError as exc:
                    if exc.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                        raise
                    time.sleep(0.2)
        else:
            import fcntl

            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        # Closing the handle releases the lock even on a crashed worker.
        yield


def sample(client, cfg, task, index, output):
    with response_lock(output):
        return _sample(client, cfg, task, index, output)


def _sample(client, cfg, task, index, output):
    prompt = task.prompt()
    identity = sample_identity(cfg, task, index)
    prev = cached_response(output, cfg, task, index)
    if prev and prev["ok"]:
        return prev
    history = list(prev.get("prior_failures", [])) if prev else []
    if prev:
        history.append(
            {
                k: prev[k]
                for k in (
                    "started_at",
                    "status",
                    "attempts",
                    "elapsed_ms",
                    "usage",
                    "error",
                )
                if k in prev
            }
        )
    started_at = datetime.datetime.now(datetime.UTC).isoformat()
    start = time.monotonic()
    try:
        if (
            cfg.get("stream_sampling", cfg["protocol"] == "gemini_generate_content")
            and cfg["protocol"] != "openai_responses"
        ):
            response = streamed(client, SYSTEM, prompt)
        else:
            response = client.complete(SYSTEM, prompt)
    except (
        OSError,
        ValueError,
        http.client.HTTPException,
        EOFError,
        TypeError,
        KeyError,
    ) as exc:
        failed = {
            "ok": False,
            "status": None,
            "error": type(exc).__name__,
            "identity": identity,
            "started_at": started_at,
            "elapsed_ms": round((time.monotonic() - start) * 1000),
        }
        if history:
            failed["prior_failures"] = history
        write_json(output, failed)
        return failed
    info = {
        "ok": response.ok,
        "started_at": started_at,
        "status": response.status,
        "identity": identity,
        "elapsed_ms": response.elapsed_ms,
        "attempts": response.attempt_count,
    }
    if history:
        info["prior_failures"] = history
    raw = response.raw if isinstance(response.raw, dict) else {}
    info["usage"] = usage_counts(raw)
    if response.ok:
        observed = raw.get("modelVersion") or raw.get("model") or ""
        if client.api_key in response.content or client.api_key in str(observed):
            raise ValueError("response failed redaction check")
        finish = raw.get("finishReason") or next(
            (c.get("finishReason") for c in raw.get("candidates", []) if c.get("finishReason")),
            None,
        )
        if not finish and raw.get("choices"):
            finish = raw["choices"][0].get("finish_reason")
        if finish in (
            "MAX_TOKENS",
            "STOP",
            "SAFETY",
            "RECITATION",
            "length",
            "stop",
            "OTHER",
        ):
            info["finish_reason"] = finish
        info.update(
            content=response.content,
            observed=observed
            if isinstance(observed, str) and re.fullmatch(r"[A-Za-z0-9./:_-]{1,100}", observed)
            else None,
        )
    else:
        info["error"] = (
            f"HTTP {response.status}"
            if response.status and response.status >= 400
            else "incomplete"
            if response.status
            else "network"
        )
        if isinstance(response.raw, dict) and isinstance(response.raw.get("error"), dict):
            code = response.raw["error"].get("code")
            if code and re.fullmatch("[A-Za-z_0-9-]{1,32}", str(code)) and str(code) != client.api_key:
                info["code"] = str(code)
    write_json(output, info)
    return info
