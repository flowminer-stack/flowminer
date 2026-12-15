# AI Model Health Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let the operator test the configured LLM with one click and see its true state, so a wrong API key appears as an error instead of a silent templated answer.

**Architecture:** Add `llm.probe()` beside `llm.complete()`. Unlike `complete()`, `probe()` does not swallow provider exceptions, so the real HTTP error reaches the caller. Expose it through an admin-only `POST /api/v1/system-settings/llm/test` route and surface it as a button plus a status line in the existing AI tab.

**Tech Stack:** FastAPI, SQLAlchemy 2 async, starlette `run_in_threadpool`, pytest with `asyncio_mode = auto`, React 18, TypeScript, axios.

---

## Root cause this plan fixes

`app/services/ai/llm.py:341` `complete()` wraps every provider call in
`try / except Exception` and returns `_null_complete(...)` on failure. A wrong
API key produces templated text, never an error. `is_llm_configured()`
(`llm.py:314`) only checks `bool(_api_key(provider))`, meaning it reports
`True` for any non-empty string. The Settings tab has no test action, so the
operator cannot distinguish "working" from "silently degrading".

## File map

| File | Responsibility |
|---|---|
| `backend/app/services/ai/llm.py` | Add `probe()`, the only call path that lets provider errors escape |
| `backend/app/api/system_settings.py` | Add `POST /llm/test`, admin only, returns a typed result |
| `backend/tests/test_llm_probe.py` | Unit tests for `probe()` |
| `backend/tests/test_llm_test_endpoint.py` | Route tests: auth, success, provider error |
| `frontend/src/types/ai.ts` | `LLMTestResult` type, beside the other AI types |
| `frontend/src/api/systemSettings.ts` | `testLLM()` client method |
| `frontend/src/components/Settings/AISettingsTab.tsx` | Test button, status line, result rendering |

## Conventions to follow

- Tests use the fixtures in `backend/tests/conftest.py`: `client`,
  `make_user(role=UserRole.admin)`, `auth_header(token)`, `db_session`.
  `UserRole` has exactly three members: `admin`, `analyst`, `viewer`.
  There is no `user` member. The factory default is `analyst`.
- `backend/pytest.ini` sets `asyncio_mode = auto`, `testpaths = tests` and
  `addopts = -q --tb=short`. The default suite is offline; the `integration`
  marker needs Docker and the `live` marker reaches external services.
- Run the tests inside the running backend container. This is verified working:
  `tests/` is mounted read-only by `docker-compose.local-patch.yml`, and the
  image already ships pytest, pytest-asyncio, aiosqlite, httpx and respx. The
  two env overrides are mandatory, because `tests/conftest.py` uses
  `os.environ.setdefault` for both URLs and therefore does NOT override the
  Postgres URLs this stack exports. Without them the app engine would point at
  the live database during a test run:

```bash
docker exec -e DATABASE_URL="sqlite+aiosqlite:///:memory:" \
            -e SYNC_DATABASE_URL="sqlite:///:memory:" \
            flowminer-backend-1 python -m pytest -p no:cacheprovider -p no:warnings --tb=short <path>
```

  Do not add `-q`: `pytest.ini` already sets it in `addopts`, and the doubled
  flag suppresses the summary line, so a passing run would print only dots with
  no `N passed` to check. `-p no:cacheprovider` suppresses a warning because
  `/app` is not writable by the runtime user. There is no local Python
  environment with these dependencies, so do not try to run the suite on the
  host.

  The mount was added because the image ships the test dependencies but not the
  `tests/` directory (`.dockerignore` keeps the build context lean). If the
  mount is missing, the run fails with `file or directory not found:
  tests/...`. Recreate the container once with:

```bash
docker compose -f docker-compose.yml -f docker-compose.localhost.yml \
  -f docker-compose.local-patch.yml up -d --no-deps --force-recreate backend
```
- Never print an API key. The response carries only booleans and a four
  character preview, consistent with `LLMConfigResponse`.

---

### Task 1: `probe()` in the LLM service

**Files:**
- Modify: `backend/app/services/ai/llm.py` (append after `complete()`, which ends at line 368)
- Test: `backend/tests/test_llm_probe.py`

The purpose of `probe()` is to make failure visible. `complete()` keeps its
current fallback behaviour for chat, because a chat turn should still answer
when the provider blinks. The probe path must not inherit that behaviour.

The four provider helpers already have the signature
`(system, user, *, temperature, model)`, so the call below matches them without
changes.

- [ ] **Step 1: Write the failing test**

```python
"""probe() must report the real provider outcome instead of falling back."""

from app.services.ai import llm


def test_probe_reports_unconfigured_null_provider():
    """With the null provider there is nothing to test and no error."""
    result = llm.probe(provider="null")
    assert result["ok"] is False
    assert result["provider"] == "null"
    assert "no provider" in result["error"].lower()


def test_probe_surfaces_provider_exception(monkeypatch):
    """A failing provider call must reach the caller, not become null text."""

    def boom(*args, **kwargs):
        raise RuntimeError("401 invalid api key")

    monkeypatch.setattr(llm, "_provider", lambda: "openrouter")
    monkeypatch.setattr(llm, "_api_key", lambda p=None: "sk-or-v1-bogus")
    monkeypatch.setattr(llm, "_openrouter_complete", boom)

    result = llm.probe(provider="openrouter")

    assert result["ok"] is False
    assert "401 invalid api key" in result["error"]
    assert result["latency_ms"] >= 0


def test_probe_reports_success(monkeypatch):
    monkeypatch.setattr(llm, "_provider", lambda: "openrouter")
    monkeypatch.setattr(llm, "_api_key", lambda p=None: "sk-or-v1-good")
    monkeypatch.setattr(llm, "_openrouter_complete", lambda *a, **k: "pong")

    result = llm.probe(provider="openrouter", model="openai/gpt-4.1-mini")

    assert result["ok"] is True
    assert result["error"] is None
    assert result["model"] == "openai/gpt-4.1-mini"
```

- [ ] **Step 2: Run the test, expect failure**

Run: `cd backend && python -m pytest tests/test_llm_probe.py -v`
Expected: FAIL, `AttributeError: module 'app.services.ai.llm' has no attribute 'probe'`

- [ ] **Step 3: Implement `probe()`**

Append to `backend/app/services/ai/llm.py`, directly after `complete()`:

```python
def probe(provider: str | None = None, model: str | None = None) -> dict:
    """Test the configured provider with a minimal real call.

    Unlike :func:`complete`, this never falls back to the null provider and
    never hides an exception. The Settings UI needs the truth: a wrong key
    must read as a failure, not as templated text.

    Returns a plain dict so the route can pass it through without a second
    schema: ``ok``, ``provider``, ``model``, ``latency_ms``, ``error``.
    """
    import time as _time

    p = provider or _provider()
    resolved_model = model or _model(p)
    started = _time.monotonic()

    if p == "null":
        return {
            "ok": False,
            "provider": p,
            "model": resolved_model,
            "latency_ms": 0,
            "error": "No provider configured (null provider).",
        }

    if p != "ollama" and not _api_key(p):
        return {
            "ok": False,
            "provider": p,
            "model": resolved_model,
            "latency_ms": 0,
            "error": f"No API key stored for provider '{p}'.",
        }

    callers = {
        "anthropic": _anthropic_complete,
        "openai": _openai_complete,
        "openrouter": _openrouter_complete,
        "ollama": _ollama_complete,
    }
    caller = callers.get(p)
    if caller is None:
        return {
            "ok": False,
            "provider": p,
            "model": resolved_model,
            "latency_ms": 0,
            "error": f"Unknown provider '{p}'.",
        }

    try:
        text = caller(
            "Reply with the single word pong.",
            "ping",
            temperature=0.0,
            model=resolved_model,
        )
    except Exception as exc:
        return {
            "ok": False,
            "provider": p,
            "model": resolved_model,
            "latency_ms": int((_time.monotonic() - started) * 1000),
            "error": f"{type(exc).__name__}: {str(exc)[:400]}",
        }

    return {
        "ok": True,
        "provider": p,
        "model": resolved_model,
        "latency_ms": int((_time.monotonic() - started) * 1000),
        "error": None,
        "sample": (text or "").strip()[:80],
    }
```

- [ ] **Step 4: Run the test, expect pass**

Run: `cd backend && python -m pytest tests/test_llm_probe.py -v`
Expected: 3 passed

- [ ] **Step 5: Commit**

```bash
git add backend/app/services/ai/llm.py backend/tests/test_llm_probe.py
git commit -m "feat(ai): add llm.probe() that surfaces real provider errors"
```

---

### Task 2: The test route

**Files:**
- Modify: `backend/app/api/system_settings.py` (after the `PUT /llm` handler, around line 205)
- Test: `backend/tests/test_llm_test_endpoint.py`

- [ ] **Step 1: Write the failing test**

```python
"""POST /system-settings/llm/test reports the true provider state."""

from app.models import UserRole
from app.services.ai import llm
from tests.conftest import auth_header


async def test_requires_admin(client, make_user):
    _user, token = await make_user(role=UserRole.viewer)
    r = await client.post("/api/v1/system-settings/llm/test", headers=auth_header(token))
    assert r.status_code == 403


async def test_reports_success(client, make_user, monkeypatch):
    _admin, token = await make_user(role=UserRole.admin)
    monkeypatch.setattr(
        llm,
        "probe",
        lambda **kw: {"ok": True, "provider": "openrouter", "model": "m",
                      "latency_ms": 42, "error": None, "sample": "pong"},
    )
    r = await client.post("/api/v1/system-settings/llm/test", headers=auth_header(token))
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    assert body["latency_ms"] == 42


async def test_reports_failure_without_leaking_key(client, make_user, monkeypatch):
    _admin, token = await make_user(role=UserRole.admin)
    monkeypatch.setattr(
        llm,
        "probe",
        lambda **kw: {"ok": False, "provider": "openrouter", "model": "m",
                      "latency_ms": 7, "error": "RuntimeError: 401 invalid api key",
                      "sample": None},
    )
    r = await client.post("/api/v1/system-settings/llm/test", headers=auth_header(token))
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is False
    assert "401" in body["error"]
    assert "sk-or" not in r.text
```

- [ ] **Step 2: Run the test, expect failure**

Run: `cd backend && python -m pytest tests/test_llm_test_endpoint.py -v`
Expected: FAIL, 404 because the route does not exist

- [ ] **Step 3: Implement the route**

`require_admin`, `User` and `llm` are already imported in
`backend/app/api/system_settings.py` (lines 28, 31, 32). Add only the
`run_in_threadpool` import, because `llm.probe` is synchronous and would
otherwise block the event loop:

```python
from starlette.concurrency import run_in_threadpool
```

Then add the route after the `update_llm_config` handler:

```python
class LLMTestResponse(BaseModel):
    """Outcome of a live probe against the configured provider.

    Never contains the API key. ``error`` carries the provider's own
    message, truncated, because the operator needs the real reason a key
    was rejected.
    """

    ok: bool
    provider: str
    model: str
    latency_ms: int
    error: str | None = None
    sample: str | None = None


@router.post("/llm/test", response_model=LLMTestResponse)
async def test_llm_config(
    _admin: User = Depends(require_admin),
):
    """Run one minimal call against the configured provider.

    Unlike the chat path this does not degrade silently, so the UI can
    show a red state when the key is wrong instead of showing templated
    text as if the model had answered.
    """
    result = await run_in_threadpool(llm.probe)
    return LLMTestResponse(**result)
```

- [ ] **Step 4: Run the test, expect pass**

Run: `cd backend && python -m pytest tests/test_llm_test_endpoint.py -v`
Expected: 3 passed

- [ ] **Step 5: Run the whole backend suite for regressions**

Run: `cd backend && python -m pytest -q`
Expected: no new failures versus the run before this task. Tests marked
`integration` or `live` need Docker or external services; if the local run
picks them up and fails on setup, compare against a run on the previous commit
before treating it as a regression.

- [ ] **Step 6: Commit**

```bash
git add backend/app/api/system_settings.py backend/tests/test_llm_test_endpoint.py
git commit -m "feat(settings): add admin LLM test route"
```

---

### Task 3: Frontend type and client

**Files:**
- Modify: `frontend/src/types/ai.ts` (the AI types live here; `types/index.ts` is only a barrel that re-exports `./ai`)
- Modify: `frontend/src/api/systemSettings.ts`

- [ ] **Step 1: Add the type**

Append to `frontend/src/types/ai.ts`:

```typescript
/** Live result of a probe against the configured LLM provider. */
export interface LLMTestResult {
  ok: boolean;
  provider: string;
  model: string;
  latency_ms: number;
  error: string | null;
  sample: string | null;
}
```

- [ ] **Step 2: Add the client method**

Add to the exported object in `frontend/src/api/systemSettings.ts`, beside the
existing `getLLMConfig` / `updateLLMConfig` calls, and match their naming style:

```typescript
  testLLM: async (): Promise<LLMTestResult> => {
    const { data } = await api.post<LLMTestResult>('/system-settings/llm/test');
    return data;
  },
```

Import `LLMTestResult` at the top of the file if the surrounding imports do not
already pull in the whole types module. Confirm the axios instance name used in
this file (the plan assumes `api`) and copy whatever the neighbouring methods
use.

- [ ] **Step 3: Type check**

Run: `cd frontend && npx tsc --noEmit`
Expected: no errors

- [ ] **Step 4: Commit**

```bash
git add frontend/src/types/ai.ts frontend/src/api/systemSettings.ts
git commit -m "feat(settings): add LLM test client method"
```

---

### Task 4: Test button and live state in the AI tab

**Files:**
- Modify: `frontend/src/components/Settings/AISettingsTab.tsx`

- [ ] **Step 1: Add the import, state and handler**

`axios` (line 2) and `systemSettings` (line 14) are already imported.
`axios.isAxiosError` is already used around line 104. Add only the type import:

```tsx
import type { LLMTestResult } from '@/types';
```

Then, inside the component:

```tsx
const [testing, setTesting] = useState(false);
const [testResult, setTestResult] = useState<LLMTestResult | null>(null);

const handleTest = async () => {
  setTesting(true);
  setTestResult(null);
  try {
    setTestResult(await systemSettings.testLLM());
  } catch (err) {
    const msg = axios.isAxiosError(err)
      ? (err.response?.data?.detail ?? err.message)
      : 'Test failed';
    setTestResult({
      ok: false, provider: '', model: '', latency_ms: 0,
      error: String(msg), sample: null,
    });
  } finally {
    setTesting(false);
  }
};
```

- [ ] **Step 2: Add the button next to "Save AI settings"**

```tsx
<button
  type="button"
  onClick={handleTest}
  disabled={testing}
  className="btn-primary"
>
  {testing ? 'Testing...' : 'Test model'}
</button>
```

`btn-primary` is the class the neighbouring "Save AI settings" button uses
(line 310), so the two actions sit together visually. The test action must not
save first: it tests what is stored, which is what the operator needs to know.

- [ ] **Step 3: Render the result, including the error text**

```tsx
{testResult && (
  <div
    className={
      testResult.ok
        ? 'rounded-md bg-green-50 p-3 text-sm text-green-800 dark:bg-green-950 dark:text-green-200'
        : 'rounded-md bg-red-50 p-3 text-sm text-red-800 dark:bg-red-950 dark:text-red-200'
    }
  >
    {testResult.ok ? (
      <>
        Model is online. {testResult.provider} / {testResult.model} answered in{' '}
        {testResult.latency_ms} ms.
      </>
    ) : (
      <>
        Model is offline: {testResult.error}
      </>
    )}
  </div>
)}
```

The failure branch must show the provider's own message. That single line is
the whole point of this plan: today the same condition produces a templated chat
answer with no warning anywhere.

- [ ] **Step 4: Verify in the browser against the local stack**

Start the stack if it is not already up, from the repository root:

```bash
docker compose -f docker-compose.yml -f docker-compose.localhost.yml -f docker-compose.local-patch.yml up -d
```

Then open `http://localhost:3000/settings`, AI tab, press `Test model`.

Expected with a valid OpenRouter key: green line with provider, model and
latency. Expected with an intentionally wrong key: red line quoting the
provider error, for example `RuntimeError: 401 ...`.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/components/Settings/AISettingsTab.tsx
git commit -m "feat(settings): add model test button with live status"
```

---

## Verification before completion

Do not report this plan as done until a probe result is visible in the running
UI. Evidence required:

1. `cd backend && python -m pytest tests/test_llm_probe.py tests/test_llm_test_endpoint.py -v` reports 6 passed.
2. A browser screenshot of the AI tab showing the green success line for the real configured key.
3. A second screenshot with a deliberately wrong key, showing the red line. This is the check that proves the silent fallback is really gone.

## Local staging note

The staging environment for this repository is the local compose stack above.
The three file form is mandatory: without `docker-compose.local-patch.yml` the
backend crash loops on a missing psycopg module, because SQLAlchemy 2.1 resolves
a bare `postgresql://` URL to psycopg v3 while only psycopg2 is installed. The
stack runs with the real provider key, so the probe result is real, not mocked.
No deploy step follows this plan.
