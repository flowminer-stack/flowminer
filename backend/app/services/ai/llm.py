"""LLM provider abstraction.

Supports five providers and an auto-fallback order:
  1. ``anthropic``  — Claude via the official anthropic SDK
  2. ``openai``     — GPT via the openai SDK (Azure OpenAI also works)
  3. ``openrouter`` — OpenRouter aggregator (uses the openai SDK with a
                      custom base URL; any model name OpenRouter exposes
                      is valid, e.g. ``anthropic/claude-haiku-4.5``,
                      ``openai/gpt-4o-mini``, ``meta-llama/llama-3.1-70b``)
  4. ``ollama``     — local Ollama HTTP API (great for air-gapped)
  5. ``null``       — returns a templated response instead of calling an LLM
                      (used when no provider is configured, so the UI
                      still works end-to-end for dev and demos)

The null provider is important: it means the LLM-backed features can
ship in the OSS default install without any credentials, and a user
who wires in a real provider gets an upgrade for free.

Environment variables:
  FLOWMINER_LLM_PROVIDER   anthropic | openai | openrouter | ollama | null
                           (default: null)
  ANTHROPIC_API_KEY        for the anthropic provider
  ANTHROPIC_MODEL          e.g. claude-sonnet-4-6 (default: claude-sonnet-4-6)
  OPENAI_API_KEY           for the openai provider
  OPENAI_MODEL             e.g. gpt-4o-mini (default)
  OPENROUTER_API_KEY       for the openrouter provider
  OPENROUTER_MODEL         e.g. anthropic/claude-haiku-4.5 (default)
  OPENROUTER_SITE_URL      optional ``HTTP-Referer`` header OpenRouter shows
                           on its rankings page. Harmless if unset.
  OPENROUTER_APP_NAME      optional ``X-Title`` header same purpose
  OLLAMA_HOST              e.g. http://localhost:11434 (default)
  OLLAMA_MODEL             e.g. llama3.1 (default)

Per-workload model overrides (optional — each falls back to the base model
above when unset, so the default install is unchanged). They let the cheap /
strong tiers be split per feature without changing the default chat model —
e.g. a stronger model for code generation, a cheap nano for column-mapping:
  FLOWMINER_LLM_MODEL_CHAT     chat + agent loop (workload A/B); defaults to base
  FLOWMINER_LLM_MODEL_CODE     code-gen: extract-copilot SQL, text-to-BPMN (C)
  FLOWMINER_LLM_MODEL_WRITING  grounded writing: narrate, explain-variant (D)
  MAPPING_LLM_MODEL            column-mapping classification (E); cheap/nano
Each also has a system_settings key (llm.model.chat / .code / .writing /
.mapping) that wins over the env var, so the Settings UI can override them.
"""

from __future__ import annotations

import asyncio
import contextlib
import contextvars
import functools
import inspect
import json
import logging
import os
from typing import AsyncIterator, Iterable

import httpx

from app.services.ai.prompt_safety import wrap_log_data

logger = logging.getLogger(__name__)


class LLMError(Exception):
    pass


NOT_CONFIGURED = "not_configured"
PROVIDER_ERROR = "provider_error"


class LLMUnavailable(LLMError):
    """No answer from the LLM, and why.

    ``reason`` is ``not_configured`` (no provider or no key) or
    ``provider_error`` (the provider failed, timed out or could not be
    reached). ``str(exc)`` is a sentence to show the user as is.
    """

    def __init__(self, reason: str, provider: str, detail: str | None = None) -> None:
        self.reason = reason
        self.provider = provider
        self.detail = detail
        super().__init__(unavailable_message(reason, provider, detail))

    def as_dict(self) -> dict:
        return {"reason": self.reason, "message": str(self)}


def unavailable_message(reason: str, provider: str | None = None, detail: str | None = None) -> str:
    """What to tell the user when the LLM gives no answer. Never includes
    the prompt: echoing the context back read like an answer (U-003)."""
    if reason == NOT_CONFIGURED:
        # extract-log in app.api.ai_tools looks for this opening phrase.
        return (
            "No LLM provider is configured, so AI answers are off. An admin can "
            "set one up in Settings, on the AI tab."
        )
    detail = (detail or "unknown error").rstrip(". ")
    return (
        f"The AI provider ({provider or 'unknown'}) did not answer: {detail}. "
        "Try again later, or ask an admin to check the provider, model and key in Settings, on the AI tab."
    )


def not_configured_error() -> LLMUnavailable:
    return LLMUnavailable(NOT_CONFIGURED, _provider())


def as_unavailable(exc: BaseException) -> LLMUnavailable:
    """Wrap an exception from a provider call (or a streaming loop around
    one) as :class:`LLMUnavailable`."""
    if isinstance(exc, LLMUnavailable):
        return exc
    return LLMUnavailable(PROVIDER_ERROR, _provider(), _describe_error(exc))


def _describe_error(exc: BaseException) -> str:
    """Short description of a provider failure for the user, such as
    "APIConnectionError: Connection error." or "AuthenticationError (HTTP 401)"."""
    name = type(exc).__name__
    status = getattr(exc, "status_code", None) or getattr(getattr(exc, "response", None), "status_code", None)
    if status:
        return f"{name} (HTTP {status})"
    text = " ".join(str(exc).split())[:160]
    return f"{name}: {text}" if text else name


# ─── Usage attribution + token metering ──────────────────────────────────
#
# ``llm.py`` is decoupled from request context (most entry points are plain
# ``complete`` / ``stream`` calls with no ``User``), but token metering needs
# to attribute usage to a team/user/resource. We thread that attribution
# through a contextvar that the API call sites set with ``usage_context(...)``
# for the duration of an LLM call. When unset, metering still records the
# event with no owner (team_id/user_id null) rather than dropping it.

_usage_ctx: contextvars.ContextVar[dict | None] = contextvars.ContextVar(
    "flowminer_llm_usage_ctx", default=None
)

# The event loop of the async code that started an LLM call. A provider call
# runs in a worker thread (acomplete, asyncio.to_thread), and its token usage
# has to be written from this loop: the app's database pool belongs to it.
_caller_loop: contextvars.ContextVar[asyncio.AbstractEventLoop | None] = contextvars.ContextVar(
    "flowminer_llm_caller_loop", default=None
)


def _remember_caller_loop() -> None:
    try:
        _caller_loop.set(asyncio.get_running_loop())
    except RuntimeError:
        pass


@contextlib.contextmanager
def usage_context(user=None, resource_id=None, resource_type: str | None = "event_log"):
    """Attribute LLM token usage recorded within this block to ``user`` /
    ``resource_id``. Best-effort — safe to wrap any LLM call. Works across
    ``asyncio.to_thread`` because contextvars are copied into worker threads.
    """
    token = _usage_ctx.set(
        {"user": user, "resource_id": resource_id, "resource_type": resource_type}
    )
    loop_token = None
    try:
        loop_token = _caller_loop.set(asyncio.get_running_loop())
    except RuntimeError:
        pass
    try:
        yield
    finally:
        _usage_ctx.reset(token)
        if loop_token is not None:
            _caller_loop.reset(loop_token)


def _extract_total_tokens(usage) -> int:
    """Pull a total-token count from a provider usage object/dict.

    Handles the openai shape (``total_tokens`` / ``prompt_tokens`` +
    ``completion_tokens``), the anthropic shape (``input_tokens`` +
    ``output_tokens``), and the ollama shape (``prompt_eval_count`` +
    ``eval_count``). Returns 0 when nothing usable is present.
    """
    if usage is None:
        return 0

    def _get(obj, key):
        if isinstance(obj, dict):
            return obj.get(key)
        return getattr(obj, key, None)

    total = _get(usage, "total_tokens")
    if total:
        try:
            return int(total)
        except (TypeError, ValueError):
            pass

    parts = 0
    for in_key, out_key in (
        ("prompt_tokens", "completion_tokens"),
        ("input_tokens", "output_tokens"),
        ("prompt_eval_count", "eval_count"),
    ):
        a = _get(usage, in_key)
        b = _get(usage, out_key)
        if a is not None or b is not None:
            try:
                parts = int(a or 0) + int(b or 0)
            except (TypeError, ValueError):
                parts = 0
            if parts:
                return parts
    return parts


def _record_token_usage(tokens: int) -> None:
    """Best-effort: record an ``llm_tokens`` usage event for ``tokens``.

    Central metering spot — every provider response path funnels through
    here. Never raises. Pulls owner/resource attribution from the
    ``usage_context`` contextvar if one is active. Bridges the async
    ``record_usage`` coroutine onto whatever loop is available (or spins
    one up in the worker thread), so it works from both sync (``complete``,
    ``call_with_tools`` run via ``asyncio.to_thread``) and async paths.
    """
    try:
        tokens = int(tokens)
    except (TypeError, ValueError):
        return
    if tokens <= 0:
        return

    ctx = _usage_ctx.get() or {}
    user = ctx.get("user")
    resource_id = ctx.get("resource_id")
    resource_type = ctx.get("resource_type")

    try:
        from app.services.infra.usage import record_usage
    except Exception:  # pragma: no cover - import guard
        return

    coro = record_usage(
        user,
        kind="llm_tokens",
        quantity=float(tokens),
        resource_type=resource_type,
        resource_id=str(resource_id) if resource_id is not None else None,
    )

    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None

    if loop is not None:
        # We're on an event loop (async caller) — schedule and move on.
        loop.create_task(coro)
        return

    # Worker thread started from async code (acomplete, asyncio.to_thread):
    # hand the write to that code's loop. Running it on a throwaway loop here
    # used the app's pooled asyncpg connections from a second loop, which
    # crashed the API process with a segfault when the answer came back.
    caller = _caller_loop.get()
    if caller is not None and caller.is_running():
        asyncio.run_coroutine_threadsafe(coro, caller)
        return

    # Plain sync caller with no loop anywhere (a script, a Celery task):
    # drive the coroutine on a throwaway loop. record_usage swallows its own
    # errors.
    try:
        asyncio.run(coro)
    except Exception as e:  # pragma: no cover - defensive
        logger.debug("token usage metering failed: %s", e)


def _from_system_settings(key: str) -> str | None:
    """Best-effort read from the encrypted system_settings table.

    Wrapped in a broad try/except because this function is called
    from hot LLM paths — if Postgres is unreachable or the table
    doesn't exist yet (e.g. before the first migration runs) we
    should silently fall through to env vars, not blow up the
    chat endpoint.
    """
    try:
        from app.services.system_settings import get_setting
        return get_setting(key)
    except Exception:
        return None


def _config(setting_key: str, env_key: str, default: str = "") -> str:
    """Resolve a config value from (1) system_settings table,
    (2) environment variable, (3) ``default``. The DB value wins
    when set so the Settings UI can override ``.env``."""
    db_val = _from_system_settings(setting_key)
    if db_val:
        return str(db_val)
    env_val = os.getenv(env_key, "").strip()
    if env_val:
        return env_val
    return default


def _provider() -> str:
    return _config("llm.provider", "FLOWMINER_LLM_PROVIDER", "null").lower()


def current_provider() -> str:
    """Public accessor for the configured provider (anthropic/openai/...).

    Lets callers that want a specific cheap model (e.g. the column-mapping
    suggester forcing gpt-4.1-nano) pick a provider-appropriate model id.
    """
    return _provider()


def _api_key(provider: str | None = None) -> str:
    """Return the API key for the given provider, looking in
    system_settings first, then the provider-specific env var."""
    provider = (provider or _provider()).lower()
    # All providers share a single ``llm.api_key`` row in the DB
    # because the operator picks ONE provider at a time from the
    # Settings UI. The env var fallback is provider-specific so
    # legacy ``.env`` files with multiple keys still work.
    db_val = _from_system_settings("llm.api_key")
    if db_val:
        return str(db_val)
    env_key_map = {
        "anthropic": "ANTHROPIC_API_KEY",
        "openai": "OPENAI_API_KEY",
        "openrouter": "OPENROUTER_API_KEY",
    }
    env_key = env_key_map.get(provider)
    return os.getenv(env_key, "").strip() if env_key else ""


def _model(provider: str | None = None) -> str:
    provider = (provider or _provider()).lower()
    db_val = _from_system_settings("llm.model")
    if db_val:
        return str(db_val)
    env_key_map = {
        "anthropic": ("ANTHROPIC_MODEL", "claude-sonnet-4-6"),
        "openai": ("OPENAI_MODEL", "gpt-4o-mini"),
        "openrouter": ("OPENROUTER_MODEL", "anthropic/claude-haiku-4.5"),
        "ollama": ("OLLAMA_MODEL", "llama3.1"),
    }
    env_key, default = env_key_map.get(provider, (None, ""))
    if env_key:
        return os.getenv(env_key, default)
    return default


# Per-workload model routing. Each task maps to a (system_settings key, env var)
# pair; resolution order is DB → env → None. ``None`` means "no override" so the
# caller uses the base ``_model()``. This is how the cheap/strong split is wired
# without changing the default model: e.g. point ``code`` at a strong coder and
# ``mapping`` at a cheap nano while chat stays on the base workhorse.
_TASK_MODEL_SETTING: dict[str, tuple[str, str]] = {
    "chat": ("llm.model.chat", "FLOWMINER_LLM_MODEL_CHAT"),
    "code": ("llm.model.code", "FLOWMINER_LLM_MODEL_CODE"),
    "writing": ("llm.model.writing", "FLOWMINER_LLM_MODEL_WRITING"),
    "mapping": ("llm.model.mapping", "MAPPING_LLM_MODEL"),
    "discovery": ("llm.model.discovery", "FLOWMINER_LLM_MODEL_DISCOVERY"),
}


def model_for(task: str | None = None) -> str | None:
    """Resolve the model override for a workload class, or ``None`` to use the
    base configured model.

    ``task`` is one of ``chat`` / ``code`` / ``writing`` / ``mapping`` (see
    :data:`_TASK_MODEL_SETTING`). Returns the override model id when the operator
    has set one (system_settings row first, then env var), else ``None`` so the
    call site falls back to the base ``_model()``. Unknown / empty tasks return
    ``None``. Safe to call on every request — the DB read is the same cached
    lookup the rest of config resolution uses.
    """
    keys = _TASK_MODEL_SETTING.get(task or "")
    if not keys:
        return None
    setting_key, env_key = keys
    db_val = _from_system_settings(setting_key)
    if db_val:
        return str(db_val)
    env_val = os.getenv(env_key, "").strip()
    return env_val or None


# OpenRouter provider-routing preference. ``require_parameters`` makes OpenRouter
# only route to upstream providers that support every parameter we send (tools,
# stream_options, response_format, …) — so a tool-call or structured request is
# never silently downgraded to a provider that ignores it. Scoped to the
# OpenRouter paths only; passing it to the real OpenAI API would be rejected.
_OPENROUTER_PROVIDER_PREFS: dict = {"require_parameters": True}


def _openrouter_extra_body() -> dict:
    return {"provider": dict(_OPENROUTER_PROVIDER_PREFS)}


# ─── Timeouts ─────────────────────────────────────────────────────────────
#
# The SDK defaults are a 600 s timeout and 2 retries, so one unreachable or
# overloaded provider held a request for up to 30 minutes (S-015). Every
# client below gets this timeout (per attempt) and a single retry.
_DEFAULT_TIMEOUT_S = 60.0


def _timeout() -> float:
    """Seconds to wait for one provider call: FLOWMINER_LLM_TIMEOUT_SECONDS,
    default 60."""
    raw = os.getenv("FLOWMINER_LLM_TIMEOUT_SECONDS", "").strip()
    try:
        value = float(raw) if raw else _DEFAULT_TIMEOUT_S
    except ValueError:
        value = _DEFAULT_TIMEOUT_S
    return value if value > 0 else _DEFAULT_TIMEOUT_S


def _client_kwargs(timeout: float | None = None) -> dict:
    """Timeout and retry settings for the anthropic and openai SDK clients."""
    return {"timeout": timeout or _timeout(), "max_retries": 1}


def is_llm_configured() -> bool:
    """Return True if a real LLM provider is wired up."""
    p = _provider()
    if p == "null":
        return False
    if p == "ollama":
        return True
    # All other providers require an API key — check DB first,
    # then the provider-specific env var.
    return bool(_api_key(p))


def _openrouter_default_headers() -> dict[str, str]:
    """Optional OpenRouter ranking headers. Harmless if unset."""
    headers: dict[str, str] = {}
    site = os.getenv("OPENROUTER_SITE_URL", "").strip()
    app = os.getenv("OPENROUTER_APP_NAME", "FlowMiner").strip()
    if site:
        headers["HTTP-Referer"] = site
    if app:
        headers["X-Title"] = app
    return headers


# ─── Sync (single-shot) completion ────────────────────────────────────────


def complete(
    system: str,
    user: str,
    *,
    temperature: float = 0.2,
    model: str | None = None,
    strict: bool = False,
) -> str:
    """Synchronous single-shot completion. Returns the model's text.

    Without a provider, or when the provider fails, it returns a short
    sentence saying which (see :func:`unavailable_message`). With
    ``strict=True`` it raises :class:`LLMUnavailable` instead, so API routes
    can answer with a structured "AI is off" instead of fake answer text.

    ``model`` optionally overrides the configured model for this one call (e.g.
    force a cheap ``gpt-4.1-nano`` for a small structured-extraction task, or a
    stronger coder for SQL generation, regardless of the app's main LLM model).
    Use :func:`model_for` to resolve a per-workload override. Honored on every
    provider; the value must be an id valid for the configured provider (an
    OpenRouter slug for openrouter, a bare model id for anthropic / openai /
    ollama). ``None`` uses the base configured model.
    """
    p = _provider()
    if p == "null" or not is_llm_configured():
        error = LLMUnavailable(NOT_CONFIGURED, p)
        if strict:
            raise error
        return _null_complete(system, user, error)
    try:
        if p == "anthropic":
            return _anthropic_complete(system, user, temperature=temperature, model=model)
        if p == "openai":
            return _openai_complete(system, user, temperature=temperature, model=model)
        if p == "openrouter":
            return _openrouter_complete(system, user, temperature=temperature, model=model)
        if p == "ollama":
            return _ollama_complete(system, user, temperature=temperature, model=model)
        error = LLMUnavailable(PROVIDER_ERROR, p, f"unknown provider {p!r}")
    except Exception as e:
        logger.warning("LLM provider %s failed (%s)", p, e)
        error = LLMUnavailable(PROVIDER_ERROR, p, _describe_error(e))
    if strict:
        raise error
    return _null_complete(system, user, error)


async def acomplete(
    system: str,
    user: str,
    *,
    temperature: float = 0.2,
    model: str | None = None,
    strict: bool = False,
) -> str:
    """:func:`complete` for ``async def`` callers.

    ``complete`` waits on the network synchronously; called straight from an
    async route it stopped the event loop, so one slow provider stalled
    every request on the worker, /health included (S-015). This runs it in
    a worker thread. Context variables (``usage_context``) carry over.
    """
    _remember_caller_loop()
    return await asyncio.to_thread(
        functools.partial(
            complete, system, user, temperature=temperature, model=model, strict=strict
        )
    )


def _anthropic_complete(
    system: str, user: str, temperature: float, model: str | None = None
) -> str:
    try:
        import anthropic
    except ImportError as e:
        raise LLMError("anthropic SDK not installed") from e

    model = model or _model("anthropic")
    client = anthropic.Anthropic(api_key=_api_key("anthropic"), **_client_kwargs())
    msg = client.messages.create(
        model=model,
        max_tokens=2048,
        temperature=temperature,
        system=system,
        messages=[{"role": "user", "content": user}],
    )
    _record_token_usage(_extract_total_tokens(getattr(msg, "usage", None)))
    # Extract text from the content blocks
    parts = []
    for block in msg.content:
        if hasattr(block, "text"):
            parts.append(block.text)
        elif isinstance(block, dict) and "text" in block:
            parts.append(block["text"])
    return "".join(parts)


def _openai_complete(
    system: str, user: str, temperature: float, model: str | None = None
) -> str:
    try:
        from openai import OpenAI
    except ImportError as e:
        raise LLMError("openai SDK not installed") from e

    model = model or _model("openai")
    client = OpenAI(api_key=_api_key("openai"), **_client_kwargs())
    resp = client.chat.completions.create(
        model=model,
        temperature=temperature,
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
    )
    _record_token_usage(_extract_total_tokens(getattr(resp, "usage", None)))
    return resp.choices[0].message.content or ""


def _openrouter_complete(
    system: str, user: str, temperature: float, model: str | None = None
) -> str:
    """OpenRouter uses the OpenAI-compatible chat completions API, so we
    reuse the openai SDK with a custom ``base_url`` and auth header.

    This single provider unlocks every model OpenRouter exposes —
    Claude, GPT, Gemini, Llama, DeepSeek, Mistral — under one key."""
    try:
        from openai import OpenAI
    except ImportError as e:
        raise LLMError("openai SDK not installed (required for openrouter)") from e

    model = model or _model("openrouter")
    client = OpenAI(
        api_key=_api_key("openrouter"),
        base_url="https://openrouter.ai/api/v1",
        default_headers=_openrouter_default_headers() or None,
        **_client_kwargs(),
    )
    resp = client.chat.completions.create(
        model=model,
        temperature=temperature,
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        extra_body=_openrouter_extra_body(),
    )
    _record_token_usage(_extract_total_tokens(getattr(resp, "usage", None)))
    return resp.choices[0].message.content or ""


def _ollama_complete(
    system: str, user: str, temperature: float, model: str | None = None
) -> str:
    host = os.getenv("OLLAMA_HOST", "http://localhost:11434")
    model = model or os.getenv("OLLAMA_MODEL", "llama3.1")
    with httpx.Client(timeout=_timeout()) as client:
        resp = client.post(
            f"{host}/api/chat",
            json={
                "model": model,
                "stream": False,
                "options": {"temperature": temperature},
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
            },
        )
        resp.raise_for_status()
        data = resp.json()
        _record_token_usage(_extract_total_tokens(data))
        return data.get("message", {}).get("content", "")


def _null_complete(system: str, user: str, error: LLMUnavailable | None = None) -> str:
    """Text returned instead of an answer when there is none.

    It says why: no provider configured, or the provider failed (S-016 used
    to report every failure as "not configured"). It used to append the
    first 800 characters of the prompt, which Mission Control and Ask AI then
    showed as if it were the answer (U-003).
    """
    if error is None:
        error = LLMUnavailable(NOT_CONFIGURED, _provider())
    return str(error)


# ─── Streaming completion (for chat UI) ──────────────────────────────────


async def stream(
    system: str,
    user: str,
    *,
    temperature: float = 0.2,
    model: str | None = None,
    strict: bool = False,
) -> AsyncIterator[str]:
    """Async generator yielding text chunks as the model produces them.

    ``model`` optionally overrides the configured model for this call (see
    :func:`complete`). Without a provider, or when it fails, it yields the
    :func:`unavailable_message` sentence, or with ``strict=True`` raises
    :class:`LLMUnavailable`.
    """
    p = _provider()
    if p == "null" or not is_llm_configured():
        error = LLMUnavailable(NOT_CONFIGURED, p)
        if strict:
            raise error
        yield _null_complete(system, user, error)
        return

    try:
        if p == "anthropic":
            async for chunk in _anthropic_stream(system, user, temperature, model):
                yield chunk
            return
        if p == "openai":
            async for chunk in _openai_stream(system, user, temperature, model):
                yield chunk
            return
        if p == "openrouter":
            async for chunk in _openrouter_stream(system, user, temperature, model):
                yield chunk
            return
        if p == "ollama":
            async for chunk in _ollama_stream(system, user, temperature, model):
                yield chunk
            return
        error = LLMUnavailable(PROVIDER_ERROR, p, f"unknown provider {p!r}")
    except Exception as e:
        logger.warning("LLM stream %s failed (%s)", p, e)
        error = LLMUnavailable(PROVIDER_ERROR, p, _describe_error(e))
    if strict:
        raise error
    yield _null_complete(system, user, error)


async def _anthropic_stream(
    system: str, user: str, temperature: float, model: str | None = None
) -> AsyncIterator[str]:
    try:
        import anthropic
    except ImportError:
        yield _null_complete(system, user)
        return
    model = model or _model("anthropic")
    client = anthropic.AsyncAnthropic(api_key=_api_key("anthropic"), **_client_kwargs())
    async with client.messages.stream(
        model=model,
        max_tokens=2048,
        temperature=temperature,
        system=system,
        messages=[{"role": "user", "content": user}],
    ) as s:
        async for text in s.text_stream:
            yield text
        try:
            final = await s.get_final_message()
            _record_token_usage(_extract_total_tokens(getattr(final, "usage", None)))
        except Exception as e:  # pragma: no cover - metering only
            logger.debug("anthropic stream usage capture failed: %s", e)


async def _openai_stream(
    system: str, user: str, temperature: float, model: str | None = None
) -> AsyncIterator[str]:
    try:
        from openai import AsyncOpenAI
    except ImportError:
        yield _null_complete(system, user)
        return
    model = model or _model("openai")
    client = AsyncOpenAI(api_key=_api_key("openai"), **_client_kwargs())
    stream = await client.chat.completions.create(
        model=model,
        temperature=temperature,
        stream=True,
        stream_options={"include_usage": True},
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
    )
    async for chunk in stream:
        # The final usage chunk arrives with empty ``choices`` when
        # ``include_usage`` is set.
        if getattr(chunk, "usage", None):
            _record_token_usage(_extract_total_tokens(chunk.usage))
        delta = chunk.choices[0].delta.content if chunk.choices else None
        if delta:
            yield delta


async def _openrouter_stream(
    system: str, user: str, temperature: float, model: str | None = None
) -> AsyncIterator[str]:
    """Streaming via the openai SDK pointed at OpenRouter."""
    try:
        from openai import AsyncOpenAI
    except ImportError:
        yield _null_complete(system, user)
        return
    model = model or _model("openrouter")
    client = AsyncOpenAI(
        api_key=_api_key("openrouter"),
        base_url="https://openrouter.ai/api/v1",
        default_headers=_openrouter_default_headers() or None,
        **_client_kwargs(),
    )
    stream = await client.chat.completions.create(
        model=model,
        temperature=temperature,
        stream=True,
        stream_options={"include_usage": True},
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        extra_body=_openrouter_extra_body(),
    )
    async for chunk in stream:
        if getattr(chunk, "usage", None):
            _record_token_usage(_extract_total_tokens(chunk.usage))
        delta = chunk.choices[0].delta.content if chunk.choices else None
        if delta:
            yield delta


async def _ollama_stream(
    system: str, user: str, temperature: float, model: str | None = None
) -> AsyncIterator[str]:
    host = os.getenv("OLLAMA_HOST", "http://localhost:11434")
    model = model or os.getenv("OLLAMA_MODEL", "llama3.1")
    async with httpx.AsyncClient(timeout=_timeout()) as client:
        async with client.stream(
            "POST",
            f"{host}/api/chat",
            json={
                "model": model,
                "stream": True,
                "options": {"temperature": temperature},
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
            },
        ) as resp:
            resp.raise_for_status()
            async for line in resp.aiter_lines():
                if not line.strip():
                    continue
                try:
                    payload = json.loads(line)
                except json.JSONDecodeError:
                    continue
                content = payload.get("message", {}).get("content")
                if content:
                    yield content
                if payload.get("done"):
                    _record_token_usage(_extract_total_tokens(payload))
                    return


# ─── Function/tool-calling abstraction (for the agent loop) ──────────────


class StopToolLoop(Exception):
    """Raised by a tool runner to end the loop. The caller catches it."""


def _anthropic_tools_to_openai(tools: list[dict]) -> list[dict]:
    """Convert Anthropic tool schemas (name / description / input_schema)
    into OpenAI function-calling schemas (type=function / function={...}).

    Pass-through for tools already in OpenAI shape, so callers can mix
    formats. The agent endpoint registers tools in Anthropic format, but
    the chat path uses OpenAI format — this lets both flow through the
    OpenAI-style branch unchanged.
    """
    converted: list[dict] = []
    for t in tools:
        if not isinstance(t, dict):
            continue
        if t.get("type") == "function" and isinstance(t.get("function"), dict):
            converted.append(t)
            continue
        converted.append(
            {
                "type": "function",
                "function": {
                    "name": t.get("name"),
                    "description": t.get("description", ""),
                    "parameters": t.get("input_schema")
                    or {"type": "object", "properties": {}},
                },
            }
        )
    return converted


def call_with_tools(
    system: str,
    user: str,
    tools: list[dict],
    *,
    temperature: float = 0.2,
    max_turns: int = 5,
    tool_runner=None,
    model: str | None = None,
    max_result_chars: int = 4000,
    max_tokens: int = 2048,
    timeout: float | None = None,
) -> dict:
    """Run an agent loop with tool use (synchronous, provider-agnostic).

    ``tools`` is a list of tool schemas in Anthropic's tool-use format
    (name, description, input_schema). ``tool_runner`` is a function
    ``(name, args) -> result_dict`` that actually executes the tool.
    ``model`` optionally overrides the configured model for this run (see
    :func:`complete`).

    Routes to the Anthropic Messages tool-use API for the anthropic
    provider, and to the OpenAI-compatible function-calling API for the
    openai / openrouter providers (OpenRouter is FlowMiner's production
    provider). The return shape is identical across providers:
    ``{"text", "tool_calls", "turns", "provider"}``.
    """
    p = _provider()
    if not is_llm_configured():
        return {
            "text": _null_complete(system, user),
            "tool_calls": [],
            "turns": 0,
            "provider": p,
            "note": "No LLM provider configured; falling back to null.",
        }

    if p == "anthropic":
        return _anthropic_call_with_tools(
            system, user, tools,
            temperature=temperature, max_turns=max_turns, tool_runner=tool_runner,
            model=model, max_result_chars=max_result_chars, max_tokens=max_tokens, timeout=timeout,
        )
    if p in ("openai", "openrouter", "ollama"):
        return _openai_call_with_tools(
            system, user, tools,
            temperature=temperature, max_turns=max_turns, tool_runner=tool_runner,
            model=model, max_result_chars=max_result_chars, timeout=timeout,
        )

    # anything else: no server-side tool loop available.
    return {
        "text": _null_complete(system, user),
        "tool_calls": [],
        "turns": 0,
        "provider": p,
        "note": (
            "Agentic tool use requires the anthropic, openai, openrouter or "
            "ollama provider; falling back to null."
        ),
    }


def _anthropic_call_with_tools(
    system: str,
    user: str,
    tools: list[dict],
    *,
    temperature: float,
    max_turns: int,
    tool_runner,
    model: str | None = None,
    max_result_chars: int = 4000,
    max_tokens: int = 2048,
    timeout: float | None = None,
) -> dict:
    p = "anthropic"
    try:
        import anthropic
    except ImportError:
        return {"text": _null_complete(system, user), "tool_calls": [], "turns": 0, "provider": p}

    model = model or _model("anthropic")
    client = anthropic.Anthropic(api_key=_api_key("anthropic"), **_client_kwargs(timeout))

    messages = [{"role": "user", "content": user}]
    tool_calls: list[dict] = []

    for turn in range(max_turns):
        resp = client.messages.create(
            model=model,
            max_tokens=max_tokens,
            temperature=temperature,
            system=system,
            tools=tools,
            messages=messages,
        )
        _record_token_usage(_extract_total_tokens(getattr(resp, "usage", None)))
        # Collect any text parts
        text_parts = []
        tool_uses = []
        for block in resp.content:
            btype = getattr(block, "type", None)
            if btype == "text":
                text_parts.append(block.text)
            elif btype == "tool_use":
                tool_uses.append(block)

        if resp.stop_reason == "end_turn" or not tool_uses:
            return {
                "text": "".join(text_parts),
                "tool_calls": tool_calls,
                "turns": turn + 1,
                "provider": p,
            }

        # Execute each tool and append the results
        messages.append({"role": "assistant", "content": resp.content})
        tool_results = []
        for tu in tool_uses:
            name = tu.name
            args = tu.input or {}
            try:
                result = tool_runner(name, args) if tool_runner else {"error": "no runner"}
            except StopToolLoop:
                raise
            except Exception as e:
                result = {"error": str(e)}
            tool_calls.append({"name": name, "args": args, "result": result})
            tool_results.append({
                "type": "tool_result",
                "tool_use_id": tu.id,
                "content": wrap_log_data(json.dumps(result, default=str)[:max_result_chars]),
            })
        messages.append({"role": "user", "content": tool_results})

    return {
        "text": "[agent hit max turns without completing]",
        "tool_calls": tool_calls,
        "turns": max_turns,
        "provider": p,
    }


def _openai_call_with_tools(
    system: str,
    user: str,
    tools: list[dict],
    *,
    temperature: float,
    max_turns: int,
    tool_runner,
    model: str | None = None,
    max_result_chars: int = 4000,
    timeout: float | None = None,
) -> dict:
    """Synchronous OpenAI-style function-calling agent loop.

    Drives the OpenAI chat-completions API (which also backs OpenRouter
    via ``base_url``). Mirrors the streaming ``stream_with_tools`` loop but
    non-streaming, returning the same dict shape as the anthropic path so
    the frontend doesn't have to branch on provider.
    """
    p = _provider()
    try:
        from openai import OpenAI
    except ImportError:
        return {"text": _null_complete(system, user), "tool_calls": [], "turns": 0, "provider": p}

    if p == "openai":
        client = OpenAI(api_key=_api_key("openai"), **_client_kwargs(timeout))
        model = model or _model("openai")
        extra_body = None
    elif p == "ollama":
        # Ollama speaks the OpenAI protocol under /v1, tools included.
        host = os.getenv("OLLAMA_HOST", "http://localhost:11434").rstrip("/")
        client = OpenAI(api_key="ollama", base_url=f"{host}/v1", **_client_kwargs(timeout))
        model = model or os.getenv("OLLAMA_MODEL", "llama3.1")
        extra_body = None
    else:  # openrouter
        client = OpenAI(
            api_key=_api_key("openrouter"),
            base_url="https://openrouter.ai/api/v1",
            default_headers=_openrouter_default_headers() or None,
            **_client_kwargs(timeout),
        )
        model = model or _model("openrouter")
        extra_body = _openrouter_extra_body()

    oai_tools = _anthropic_tools_to_openai(tools)
    messages: list[dict] = [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]
    tool_calls: list[dict] = []

    for turn in range(max_turns):
        resp = client.chat.completions.create(
            model=model,
            temperature=temperature,
            tools=oai_tools,
            messages=messages,
            extra_body=extra_body,
        )
        _record_token_usage(_extract_total_tokens(getattr(resp, "usage", None)))

        choice = resp.choices[0] if resp.choices else None
        msg = choice.message if choice else None
        tc_list = list(getattr(msg, "tool_calls", None) or []) if msg else []

        if not tc_list:
            return {
                "text": (getattr(msg, "content", None) or "") if msg else "",
                "tool_calls": tool_calls,
                "turns": turn + 1,
                "provider": p,
            }

        # Append the assistant turn (with the tool calls) so the next
        # turn's tool messages reference valid tool_call_ids.
        messages.append(
            {
                "role": "assistant",
                "content": getattr(msg, "content", None) or None,
                "tool_calls": [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {
                            "name": tc.function.name,
                            "arguments": tc.function.arguments or "{}",
                        },
                    }
                    for tc in tc_list
                ],
            }
        )

        for tc in tc_list:
            name = tc.function.name
            raw_args = tc.function.arguments or "{}"
            try:
                args = json.loads(raw_args) if raw_args.strip() else {}
            except json.JSONDecodeError:
                args = {}
            try:
                result = tool_runner(name, args) if tool_runner else {"error": "no runner"}
            except StopToolLoop:
                raise
            except Exception as e:
                result = {"error": str(e)}
            tool_calls.append({"name": name, "args": args, "result": result})
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tc.id,
                    "content": wrap_log_data(json.dumps(result, default=str)[:max_result_chars]),
                }
            )

    return {
        "text": "[agent hit max turns without completing]",
        "tool_calls": tool_calls,
        "turns": max_turns,
        "provider": p,
    }


# ─── Streaming tool-use (for the chat UI) ────────────────────────────
#
# The chat endpoint wants to show the user live progress: "calling
# tool X… got result… continuing text…". That needs a streaming
# async generator that interleaves text chunks with tool lifecycle
# events. We yield structured envelopes:
#
#     {"kind": "text", "text": "..."}
#     {"kind": "tool_start", "id": "...", "name": "...", "args": {...}}
#     {"kind": "tool_result", "id": "...", "name": "...", "result": {...}}
#     {"kind": "tool_error", "id": "...", "name": "...", "error": "..."}
#     {"kind": "done"}
#
# The chat endpoint wraps each of these in its own NDJSON envelope
# so clients can distinguish them from plain chat chunks.
#
# Multi-provider strategy: we implement this for the openai SDK
# (which also drives OpenRouter, DeepSeek, Azure OpenAI, Fireworks,
# and many more via the ``base_url`` knob). For providers that don't
# support tool use (ollama models without function calling, or the
# null provider) we fall through to regular streaming and emit a
# single note so the client can decide whether to fall back.


async def stream_with_tools(
    system: str,
    user: str,
    tools: list[dict],
    tool_runner,
    *,
    temperature: float = 0.2,
    max_turns: int = 5,
    model: str | None = None,
):
    """Async generator that runs a tool-use loop while streaming.

    ``tools`` is in OpenAI function-calling format
    (``{"type": "function", "function": {...}}``).

    ``tool_runner(name, args)`` is a sync callable that returns a
    dict with keys ``data`` / ``render`` / ``summary`` (and optionally
    ``error``). The ``summary`` is what the LLM sees as the tool
    result content in its next turn — short enough to stay under
    context budgets. The ``render`` is for the frontend only.

    This implementation uses the openai SDK and works with any
    OpenAI-compatible endpoint (OpenAI, OpenRouter, DeepSeek, Azure
    OpenAI, etc.).
    """
    p = _provider()
    supported = p in ("openai", "openrouter")
    if not supported or not is_llm_configured():
        # Fall through to plain streaming, no tools, so at least the
        # user gets a text answer.
        yield {
            "kind": "tool_warning",
            "text": (
                "Tool-use is not available on the current LLM provider; "
                "answering in plain text."
            ),
        }
        async for chunk in stream(system, user, temperature=temperature):
            yield {"kind": "text", "text": chunk}
        yield {"kind": "done"}
        return

    try:
        from openai import AsyncOpenAI
    except ImportError:
        async for chunk in stream(system, user, temperature=temperature):
            yield {"kind": "text", "text": chunk}
        yield {"kind": "done"}
        return

    if p == "openai":
        client = AsyncOpenAI(api_key=_api_key("openai"), **_client_kwargs())
        model = model or _model("openai")
        extra_body = None
    else:  # openrouter
        client = AsyncOpenAI(
            api_key=_api_key("openrouter"),
            base_url="https://openrouter.ai/api/v1",
            default_headers=_openrouter_default_headers() or None,
            **_client_kwargs(),
        )
        model = model or _model("openrouter")
        extra_body = _openrouter_extra_body()

    messages: list[dict] = [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]

    for turn in range(max_turns):
        resp_stream = await client.chat.completions.create(
            model=model,
            temperature=temperature,
            tools=tools,
            messages=messages,
            stream=True,
            stream_options={"include_usage": True},
            extra_body=extra_body,
        )

        # Assemble the response as it streams in. Text chunks flow
        # straight through to the caller; tool-call chunks accumulate
        # because the OpenAI API sends them in pieces (name first,
        # then arguments in multiple deltas).
        response_text_parts: list[str] = []
        tool_calls_accum: dict[int, dict] = {}  # index -> {id, name, arguments}
        finish_reason: str | None = None

        async for chunk in resp_stream:
            # The final usage chunk (include_usage) carries no choices.
            if getattr(chunk, "usage", None):
                _record_token_usage(_extract_total_tokens(chunk.usage))
            if not chunk.choices:
                continue
            choice = chunk.choices[0]
            delta = choice.delta

            if delta is None:
                continue

            if getattr(delta, "content", None):
                response_text_parts.append(delta.content)
                yield {"kind": "text", "text": delta.content}

            # Tool call assembly
            tc_deltas = getattr(delta, "tool_calls", None) or []
            for tc in tc_deltas:
                idx = tc.index
                entry = tool_calls_accum.setdefault(
                    idx, {"id": None, "name": None, "arguments": ""}
                )
                if tc.id:
                    entry["id"] = tc.id
                fn = getattr(tc, "function", None)
                if fn:
                    if getattr(fn, "name", None):
                        entry["name"] = fn.name
                    if getattr(fn, "arguments", None):
                        entry["arguments"] += fn.arguments

            if choice.finish_reason:
                finish_reason = choice.finish_reason

        # End of this turn's stream. Decide what to do.
        if not tool_calls_accum:
            # No tools requested — we're done, the text has already been
            # yielded as it streamed.
            yield {"kind": "done"}
            return

        # Append the assistant turn (with the tool calls) to the
        # message history — required so the next turn's messages
        # reference valid tool_call_ids.
        assistant_msg: dict = {
            "role": "assistant",
            "content": "".join(response_text_parts) or None,
            "tool_calls": [
                {
                    "id": tc["id"],
                    "type": "function",
                    "function": {
                        "name": tc["name"],
                        "arguments": tc["arguments"] or "{}",
                    },
                }
                for tc in tool_calls_accum.values()
            ],
        }
        messages.append(assistant_msg)

        # Execute each tool and emit start/result envelopes.
        for tc in tool_calls_accum.values():
            tc_id = tc["id"]
            tc_name = tc["name"] or ""
            tc_args_raw = tc["arguments"] or "{}"
            try:
                tc_args = json.loads(tc_args_raw) if tc_args_raw.strip() else {}
            except json.JSONDecodeError:
                tc_args = {}

            yield {
                "kind": "tool_start",
                "id": tc_id,
                "name": tc_name,
                "args": tc_args,
            }

            try:
                # Tools run mining analyses; keep them off the event loop. An
                # async runner does that itself.
                if inspect.iscoroutinefunction(tool_runner):
                    result = await tool_runner(tc_name, tc_args)
                else:
                    result = await asyncio.to_thread(tool_runner, tc_name, tc_args)
            except Exception as e:
                result = {
                    "error": f"{type(e).__name__}: {str(e)[:180]}",
                    "summary": f"Tool '{tc_name}' failed.",
                    "render": None,
                    "data": None,
                }

            # Emit the full envelope (including render) to the
            # frontend, but send only the summary back to the LLM
            # — that keeps the model's context cheap and avoids
            # re-quoting the same data in the next turn.
            yield {
                "kind": "tool_result",
                "id": tc_id,
                "name": tc_name,
                "result": result,
            }

            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tc_id,
                    # Tool output holds log data: same untrusted block as
                    # the context in the user prompt (X-042).
                    "content": wrap_log_data(
                        result.get("llm")
                        or result.get("summary")
                        or json.dumps(result.get("data"), default=str)[:1500]
                    ),
                }
            )

    # Fell off the end of the turn loop.
    yield {
        "kind": "tool_warning",
        "text": f"Tool loop hit the {max_turns}-turn limit.",
    }
    yield {"kind": "done"}
