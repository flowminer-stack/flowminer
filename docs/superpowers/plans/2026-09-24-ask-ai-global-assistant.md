# Ask AI Global Assistant Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ask AI answers on every page, about the open event log when there is one and about the whole system when there is not.

**Architecture:** Add a log-free sibling of the existing chat path. A new `_build_system_context()` in `app/api/ai.py` assembles a compact picture of the installation (projects, event logs, provider state). A new `POST /api/v1/ai/system-chat` route streams an answer built from that context, reusing the plain streaming envelope that `ai_chat` already emits. The panel keeps one code path: it passes an event log id when the route has one and switches to the system route when it does not.

**Tech Stack:** FastAPI, SQLAlchemy 2 async, newline delimited JSON over `StreamingResponse`, React 18, TypeScript, Zustand.

---

## Why the current behaviour happens

Evidence gathered from the running installation and the source:

1. The entry point is already global. `frontend/src/components/Layout/Header.tsx:424`
   describes itself as "the single global entry point for the AI chat" and
   `Layout.tsx:78` mounts `FloatingAIChat` once for the app.
2. The panel takes its subject from the URL.
   `FloatingAIChat.tsx:87` runs `eventLogIdFromPath(location.pathname)`.
3. Without an id the panel renders a hint and returns early
   (`FloatingAIChat.tsx:163` and the hint block at `:165` to `:199`). The chat
   never mounts.
4. The backend has no log-free route. All four AI routes in `app/api/ai.py`
   require an event log, and `ChatRequest.event_log_id` is a required `UUID`
   (`ai.py:280`).
5. The tool catalogue is case based. `app/services/ai/chat_tools.py` runners
   take a dataframe (`run_tool`, line 670), so no existing tool can describe
   the installation.

## Facts an implementer must not get wrong

- `llm.stream()` is `async def stream(...) -> AsyncIterator[str]` (`llm.py:498`).
  It yields **plain strings**, not event dicts. The envelope is built by the
  caller. The reference implementation is `_gen_plain()` in `ai.py:456` to
  `:474`: it wraps each chunk as `{"type": "chunk", "text": chunk}`, then emits
  `{"type": "done"}`, and on error `{"type": "error", "message": ...}`. Follow
  that exactly.
- The dict based protocol `kind` belongs to `llm.stream_with_tools()`
  (`llm.py:965`), which `ai_chat` maps onto the same wire format. This plan does
  not use the tool loop, so it does not use that function.
- `StreamingResponse` in `ai_chat` (`ai.py:481`) passes
  `headers={"X-Accel-Buffering": "no", "Cache-Control": "no-cache"}`. Copy it,
  otherwise the panel waits for the whole answer instead of streaming it.
- `UserRole` has exactly three members (`app/models/user.py:12`): `admin`,
  `analyst`, `viewer`. There is no `user` member.
- `make_user` returns `(user, token)` where `user` is a real, flushed `User`
  (`tests/conftest.py:87`). No JWT decoding is needed in tests.
- Real column names: `Project.created_by`, `Project.team_id`,
  `Project.name` (`app/models/project.py:14-19`). `EventLog.project_id`,
  `EventLog.name`, `EventLog.created_at`, `EventLog.total_cases`,
  `EventLog.total_events` (`app/models/event_log.py:42-85`). There is no
  `Project.user_id`, no `EventLog.user_id` and no `EventLog.uploaded_at`.
- Visibility rule, copied from `app/api/projects.py:139`: an admin sees
  everything; everyone else sees `Project.created_by == user.id` or
  `Project.team_id == user.team_id`. Event logs have no owner of their own and
  are reached through their project.

## Design decisions locked here

- **No tool loop in this plan.** The system context is small enough to load up
  front and put in the prompt, the same way `_build_log_context` already does
  with top five variants, bottlenecks and insights. A system tool catalogue is
  only needed once write actions arrive in P2. Reason: the existing tool runner
  is synchronous while a system tool needs async database access, so adding
  tools here would force a much larger change for no gain.
- **One route, two subjects.** The panel picks the route from whether an event
  log is in scope. There is no intent guessing.
- **Bounded context.** Top twenty projects and twenty event logs, with the true
  totals stated, so a large installation cannot blow up the prompt.
- **Visible chip.** The panel shows which subject it is answering about.

## File map

| File | Responsibility |
|---|---|
| `backend/app/api/ai.py` | Add `_build_system_context()`, `SystemChatRequest`, `POST /system-chat` |
| `backend/tests/test_ai_system_chat.py` | Context builder and route tests |
| `frontend/src/api/ai.ts` | `systemChatStream()` beside the existing `chatStream()` |
| `frontend/src/components/AI/FloatingAIChat.tsx` | System mode, route switch, context chip |

No new type is needed: `ChatStreamHandlers` in `frontend/src/types/ai.ts:83`
already describes the handler set both routes use.

## Conventions to follow

- Tests use `backend/tests/conftest.py` fixtures: `client`,
  `make_user(role=...)`, `auth_header(token)`, `db_session`.
- `backend/pytest.ini` sets `asyncio_mode = auto`, `testpaths = tests`,
  `addopts = -q --tb=short`, and defines `unit`, `integration` and `live`
  markers. The default CI suite is `unit`; `integration` needs Docker.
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
  no `N passed` to check. There is no local Python environment with these
  dependencies, so do not try to run the suite on the host. `docker-compose.local-patch.yml`
  also mounts `./backend/app` over `/app/app`, so backend source changes are
  visible to the next test run with no rebuild. The running uvicorn does NOT
  reload (there is no `--reload` in the image), so verifying a new route in the
  browser needs a backend restart. If the run fails with `file or directory not
  found: tests/...`, the mount is missing; recreate the backend container with
  the three file command and `--no-deps --force-recreate backend`.
- The wire format on both routes is exactly `type=chunk`, `type=done` and
  `type=error`. The tool variants (`tool_start`, `tool_result`) exist only on
  the log route with `use_tools=true`.
- Never raise on a missing context fetch. `_build_log_context` documents itself
  as best effort; the system builder follows the same rule and logs a warning.

---

### Task 1: System context builder

**Files:**
- Modify: `backend/app/api/ai.py` (add after `_build_log_context`, which starts at line 173)
- Test: `backend/tests/test_ai_system_chat.py`

- [ ] **Step 1: Write the failing test**

```python
"""The system context describes the installation, not one event log."""

from app.models import UserRole
from app.services.ai import llm
from tests.conftest import auth_header


async def test_system_context_lists_projects(client, make_user, db_session):
    from app.api.ai import _build_system_context

    user, token = await make_user(role=UserRole.admin)
    created = await client.post(
        "/api/v1/projects", json={"name": "Context Project"}, headers=auth_header(token)
    )
    assert created.status_code in (200, 201)

    text = await _build_system_context(db_session, user)

    assert "Context Project" in text
    assert "event log" in text.lower()


async def test_system_context_survives_empty_installation(client, make_user, db_session):
    from app.api.ai import _build_system_context

    user, _token = await make_user(role=UserRole.analyst)

    text = await _build_system_context(db_session, user)

    assert isinstance(text, str)
    assert text.strip() != ""
    assert "Projects visible to this user: 0" in text
```

- [ ] **Step 2: Run the test, expect failure**

Run: the container test command from Conventions with `tests/test_ai_system_chat.py`
Expected: FAIL, `ImportError: cannot import name '_build_system_context'`

- [ ] **Step 3: Implement the builder**

Add to `backend/app/api/ai.py`, directly after `_build_log_context`:

```python
def _visible_projects_filter(user: User):
    """Row level filter for projects, matching app/api/projects.py.

    Admins see everything. Everyone else sees projects they created plus
    projects owned by their team. Kept as a function so the event log
    query below can reuse it instead of restating the rule.
    """
    from sqlalchemy import or_

    if user.role == UserRole.admin:
        return None
    visibility = [Project.created_by == user.id]
    if user.team_id is not None:
        visibility.append(Project.team_id == user.team_id)
    return or_(*visibility)


async def _build_system_context(db: AsyncSession, user: User) -> str:
    """Compact description of the installation for a log free chat turn.

    Covers what a question like "which processes do I have" or "what did
    the last import do" actually needs: the projects the user can see,
    their event logs, and the provider state. Bounded to twenty rows per
    section with the true total stated, so a large installation cannot
    blow up the prompt.

    Best effort, matching ``_build_log_context``: a failing fetch is
    logged and dropped rather than raised, so a chat turn still answers
    when one section is unavailable.
    """
    from sqlalchemy import func, select

    lines: list[str] = ["# System context (the whole installation)"]
    project_filter = _visible_projects_filter(user)

    try:
        project_query = select(Project)
        if project_filter is not None:
            project_query = project_query.where(project_filter)

        total_projects = await db.scalar(
            select(func.count()).select_from(project_query.subquery())
        )
        lines.append(f"Projects visible to this user: {total_projects or 0}")

        projects = (
            await db.execute(project_query.order_by(Project.name).limit(20))
        ).scalars().all()
        if projects:
            lines.append("Projects:")
            for p in projects:
                lines.append(f"  - {p.name} (id {p.id})")
    except Exception as exc:
        logger.warning("system context projects failed: %s", exc)

    try:
        log_query = select(EventLog).join(
            Project, EventLog.project_id == Project.id
        )
        if project_filter is not None:
            log_query = log_query.where(project_filter)

        total_logs = await db.scalar(
            select(func.count()).select_from(log_query.subquery())
        )
        lines.append(f"Event logs visible to this user: {total_logs or 0}")

        logs = (
            await db.execute(log_query.order_by(EventLog.created_at.desc()).limit(20))
        ).scalars().all()
        if logs:
            lines.append("Most recent event logs:")
            for log in logs:
                lines.append(
                    f"  - {log.name} (id {log.id}, {log.total_cases or 0} cases, "
                    f"{log.total_events or 0} events)"
                )
    except Exception as exc:
        logger.warning("system context event logs failed: %s", exc)

    lines.append(
        f"LLM provider: {llm.current_provider()} (configured: {llm.is_llm_configured()})"
    )
    lines.append(
        "If the user asks about a specific event log, name the log and say which "
        "one you mean. If the answer needs numbers this context does not carry, "
        "say what is missing instead of guessing."
    )
    return "\n".join(lines)
```

Add `UserRole` and `EventLog` and `Project` to the model imports at the top of
`ai.py` (line 47 currently reads `from app.models import User`). Both new
functions need `Project` and `UserRole` at module scope. Do not add a
function-local import with an alias: `_visible_projects_filter` is a top level
function and would raise `NameError` on `UserRole.admin`, and its caller sits
outside the `try` blocks, so that error would surface as a 500 on the route
instead of a dropped section.

- [ ] **Step 4: Run the test, expect pass**

Run: the container test command from Conventions with `tests/test_ai_system_chat.py`
Expected: 2 passed

- [ ] **Step 5: Commit**

```bash
git add backend/app/api/ai.py backend/tests/test_ai_system_chat.py
git commit -m "feat(ai): add system context builder"
```

---

### Task 2: The log free chat route

**Files:**
- Modify: `backend/app/api/ai.py` (add after the `ai_chat` handler, which ends around line 487)
- Test: `backend/tests/test_ai_system_chat.py` (same file, new cases)

- [ ] **Step 1: Write the failing tests**

```python
async def test_system_chat_requires_auth(client):
    r = await client.post("/api/v1/ai/system-chat", json={"question": "hello"})
    assert r.status_code in (401, 403)


async def test_system_chat_streams_without_an_event_log(client, make_user, monkeypatch):
    _user, token = await make_user(role=UserRole.analyst)

    seen = {}

    async def fake_stream(system, user_msg, **kwargs):
        seen["system"] = system
        seen["user"] = user_msg
        yield "You have one project."
        yield " It has one log."

    monkeypatch.setattr(llm, "stream", fake_stream)

    r = await client.post(
        "/api/v1/ai/system-chat",
        json={"question": "which processes do I have?", "stream": True},
        headers=auth_header(token),
    )
    assert r.status_code == 200
    assert '"type": "chunk"' in r.text
    assert '"type": "done"' in r.text
    assert "You have one project." in r.text
    assert "System context" in seen["system"]


async def test_system_chat_reports_stream_errors(client, make_user, monkeypatch):
    _user, token = await make_user(role=UserRole.analyst)

    async def broken_stream(system, user_msg, **kwargs):
        yield "partial"
        raise RuntimeError("provider exploded")

    monkeypatch.setattr(llm, "stream", broken_stream)

    r = await client.post(
        "/api/v1/ai/system-chat",
        json={"question": "summary?", "stream": True},
        headers=auth_header(token),
    )
    assert r.status_code == 200
    assert '"type": "error"' in r.text
    assert "provider exploded" in r.text


async def test_system_chat_non_streaming(client, make_user, monkeypatch):
    _user, token = await make_user(role=UserRole.analyst)
    monkeypatch.setattr(llm, "complete", lambda *a, **k: "One project.")

    r = await client.post(
        "/api/v1/ai/system-chat",
        json={"question": "summary?", "stream": False},
        headers=auth_header(token),
    )
    assert r.status_code == 200
    assert r.json()["answer"] == "One project."
```

The `fake_stream` above yields strings, matching the real `llm.stream`
(`llm.py:498`). Do not build it from event dicts: that would test a stream the
real code never produces.

- [ ] **Step 2: Run the tests, expect failure**

Run: the container test command from Conventions with `tests/test_ai_system_chat.py`
Expected: FAIL, 404 on `/api/v1/ai/system-chat`

- [ ] **Step 3: Implement the route**

Add to `backend/app/api/ai.py` after `ai_chat`:

```python
class SystemChatRequest(BaseModel):
    """Chat turn without an event log.

    ``event_log_id`` is deliberately absent: adding it later would let one
    request mix two subjects, and the caller always knows which it wants.
    """

    question: str
    stream: bool = True


@router.post("/system-chat")
async def ai_system_chat(
    body: SystemChatRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Answer a question about the installation instead of one event log.

    Emits the same newline delimited JSON envelope as ``/chat`` so the
    panel parses both routes with one code path. No tool loop: the system
    context is small and is loaded up front.
    """
    context = await _build_system_context(db, current_user)
    user_prompt = (
        f"Context for the installation the user is asking about:\n\n{context}\n\n"
        f"User question: {body.question}"
    )
    chat_model = llm.model_for("chat")

    if not body.stream:
        with llm.usage_context(user=current_user, resource_type=None):
            text = llm.complete(_SYSTEM_CHAT_PROMPT, user_prompt, model=chat_model)
        return {"answer": text, "llm_configured": llm.is_llm_configured()}

    async def _gen_system():
        with llm.usage_context(user=current_user, resource_type=None):
            try:
                async for chunk in llm.stream(
                    _SYSTEM_CHAT_PROMPT, user_prompt, model=chat_model
                ):
                    yield json.dumps({"type": "chunk", "text": chunk}) + "\n"
                yield json.dumps({"type": "done"}) + "\n"
            except Exception as e:
                logger.exception("ai_system_chat stream failed")
                yield json.dumps({
                    "type": "error",
                    "message": f"{type(e).__name__}: {str(e)[:300]}",
                }) + "\n"

    return StreamingResponse(
        _gen_system(),
        media_type="application/x-ndjson",
        headers={"X-Accel-Buffering": "no", "Cache-Control": "no-cache"},
    )
```

For `_SYSTEM_CHAT_PROMPT`, write the text out in full rather than slicing
`_SYSTEM_PROMPT` at a marker. A string split that silently produces the wrong
prompt is worse than a duplicated paragraph:

```python
_SYSTEM_CHAT_PROMPT = (
    "You are FlowMiner's assistant for the whole installation. The user has "
    "not opened a specific event log, so answer about the system: which "
    "projects and event logs exist, what state they are in, and how to use "
    "the product. Cite the names and ids from the context. If the question "
    "needs numbers that the context does not carry, say so and name the page "
    "where the user can find them. Offer one concrete next step.\n\n"
    "Output format: GitHub-flavoured Markdown. Use **bold** for names and the "
    "single most important number, `backticks` for identifiers, and bulleted "
    "lists when listing more than two items. Do NOT use code fences, tables "
    "or HTML. Skip headings for short answers. Keep answers under ~180 words "
    "unless the user explicitly asks for a long write-up."
)
```

`json`, `StreamingResponse`, `llm`, `db`, `current_user` and `logger` are all
already in scope in `ai.py`; no new import is needed.

- [ ] **Step 4: Run the tests, expect pass**

Run: the container test command from Conventions with `tests/test_ai_system_chat.py`
Expected: 6 passed

- [ ] **Step 5: Run the full backend suite**

Run: the container test command from Conventions with `tests` to run the whole
suite. The marker gated connector tests skip in the container, so the full run
is safe and needs no `-m unit` filter.
Expected: no new failures versus the run before this task

- [ ] **Step 6: Commit**

```bash
git add backend/app/api/ai.py backend/tests/test_ai_system_chat.py
git commit -m "feat(ai): add system chat route without an event log"
```

---

### Task 3: Frontend client method

**Files:**
- Modify: `frontend/src/api/ai.ts` (beside `chatStream`, which starts at line 32)

- [ ] **Step 1: Add `systemChatStream`**

Copy the whole body of `chatStream` and change three things: the URL becomes
`/api/v1/ai/system-chat`, the request body carries only `question` and
`stream: true`, and the `eventLogId` parameter is gone. Keep everything else
identical: the `localStorage.getItem('flowminer_token')` header, the reader
loop, the newline splitting, and every handler call. The handler set is exactly
`onChunk`, `onToolStart?`, `onToolResult?` and `onWarning?`
(`frontend/src/types/ai.ts:83`). There is no `onDone` and no `onError`: the
`done` type is a no-op and failures reach the caller through `throw`, which the
component already catches. The backend emits the identical envelope, so the
parsing must not diverge.

Do not extract a shared helper for the two methods in this task. The duplication
is two dozen lines and the reader loop is the part most likely to need
route-specific handling later; unify only if a third caller appears.

- [ ] **Step 2: Type check**

Run: `docker compose -f docker-compose.yml -f docker-compose.localhost.yml -f docker-compose.local-patch.yml build frontend`

There is no `node_modules` in the working tree, so `npx tsc --noEmit` cannot run
on the host (`tsc: command not found`). The frontend image build runs
`tsc && vite build`, so a successful build is the typecheck. Confirm the change
really reached the bundle instead of trusting a cached layer:

```bash
docker run --rm ghcr.io/flowminer-stack/flowminer-frontend:v0.1.0 sh -c \
  'grep -rho "system-chat" /usr/share/nginx/html/assets/*.js | sort -u'
```

Expected: a match. No output means the build reused a stale layer.

---

### Task 4: Panel answers without an event log

**Files:**
- Modify: `frontend/src/components/AI/FloatingAIChat.tsx`

Three edits, all in this file.

- [ ] **Step 1: Replace the early return with system mode**

Delete the `if (!eventLogId)` block at lines 165 to 199, the one that renders
"Open a specific event log first". The panel must render the normal chat body on
every route.

- [ ] **Step 2: Route the send to the right subject**

In the send handler around line 253, the component currently passes the handler
object inline to `aiApi.chatStream(eventLogId, enriched, { ... })`. Extract that
inline object into a local `const handlers = { ... }` first, with no change to
its contents, then branch on the subject:

```tsx
const stream = eventLogId
  ? aiApi.chatStream(eventLogId, enriched, handlers)
  : aiApi.systemChatStream(enriched, handlers);
await stream;
```

Keep the existing `pagePreamble` and `filterPreamble` enrichment for both
branches. On a non-log route `filterPreamble` is empty already, so only the page
line survives, which is the context the system route can use.

- [ ] **Step 3: Reset log specific state in system mode**

The suggestions effect at lines 134 to 157 returns early on `!eventLogId`
without clearing. Without a change, an operator who previously had a log page
open keeps seeing that log's suggestions and stale `topFindings` while the panel
is answering about the system. Add the reset, and keep the existing guard for a
closed panel so the server fetch still only runs while the panel is open:

```tsx
useEffect(() => {
  if (!eventLogId) {
    setSuggestions(DEFAULT_SUGGESTIONS);
    setTopFindings([]);
    return;
  }
  if (!open) return;
  // ... unchanged fetch below
```

Do not fold the two guards into `if (!open || !eventLogId)`: that would also
clear the list every time the panel closes, which is not the intent here.

- [ ] **Step 4: Add the context chip**

Under the panel header, render which subject is in scope:

```tsx
<div className="border-b border-line px-4 py-1.5 text-[11px] text-fg-muted">
  {eventLogId
    ? 'Answering about the open event log. Switch pages to change it.'
    : 'Answering about the whole system. Open an event log to ask about it.'}
</div>
```

The wording matters: it tells the operator why an answer is about the
installation rather than the log they remember opening.

- [ ] **Step 5: Drop now unused imports**

Removing the early return may leave an icon import unused. Run the linter to
find them rather than guessing:

Run: `cd frontend && npx eslint src/components/AI/FloatingAIChat.tsx`
Expected: no unused import warnings

- [ ] **Step 6: Build check**

Run: `cd frontend && npx tsc --noEmit`
Expected: no errors

- [ ] **Step 7: Commit**

```bash
git add frontend/src/components/AI/FloatingAIChat.tsx
git commit -m "feat(ai): let the panel answer about the whole system"
```

---

### Task 5: Verify in the running stack

**Files:** none changed. This task produces evidence.

- [ ] **Step 1: Rebuild the two images and restart**

Run from the repository root:

```bash
docker compose -f docker-compose.yml -f docker-compose.localhost.yml -f docker-compose.local-patch.yml up -d --build backend frontend
```

The three file form is mandatory. Without `docker-compose.local-patch.yml` the
backend crash loops on a missing psycopg module, because SQLAlchemy 2.1 resolves
the bare `postgresql://` URL to psycopg v3 while only psycopg2 is installed.

- [ ] **Step 2: Confirm all six containers are healthy**

Run: `docker compose ps`
Expected: db, redis, backend, worker, beat, frontend all up, backend healthy

- [ ] **Step 3: Get a token**

Log in through the UI or mint a token with the JSON login route and capture it
into a file. Note that `POST /api/v1/auth/login` expects an
`OAuth2PasswordRequestForm` (the email goes in the `username` field) and returns
422 for a JSON body; the JSON variant is `POST /api/v1/auth/login/json`
(`auth.py:198`). Both routes are rate limited to 10 per minute.

```bash
curl -s -X POST http://localhost:3000/api/v1/auth/login/json \
  -H 'Content-Type: application/json' \
  -d '{"email":"admin@flowminer.local","password":"<local admin password>"}' \
  | python3 -c 'import json,sys; print(json.load(sys.stdin)["access_token"])' \
  > /tmp/fm-token.txt
```

The local admin password is the one chosen during installation.

- [ ] **Step 4: Check the route answers without a log id**

```bash
TOKEN=$(cat /tmp/fm-token.txt)
curl -s -X POST http://localhost:3000/api/v1/ai/system-chat \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"question":"Which projects and event logs exist?","stream":false}'
```

Expected: JSON with an `answer` naming the real project and log from the local
database, and `llm_configured: true`.

- [ ] **Step 5: Drive the panel from a page that has no event log**

Log in as `admin@flowminer.local`, open `/projects`, click `Ask AI`, ask "Which
projects do I have and how many cases are in the sample log?". Capture a
screenshot showing the answer and the chip reading "Answering about the whole
system".

- [ ] **Step 6: Prove the log context still works**

Open `/mission-control/<log id>`, click `Ask AI`, ask "What is the bottleneck?".
Expected: the chip reads "Answering about the open event log" and the answer
names `decide`, which is the real bottleneck of `docs/examples/running-example.csv`.

- [ ] **Step 7: Report**

State which screenshot shows which subject. Do not report success from the curl
alone: the operator's requirement is that the panel works when clicked, so the
panel is what must be shown working.

---

## Verification before completion

Do not call this plan done until all four hold:

1. `cd backend && python -m pytest tests/test_ai_system_chat.py -v` reports 6 passed.
2. `docker compose ps` shows six healthy containers.
3. A screenshot of the panel open on `/projects`, answering about the system, with the chip naming system context.
4. A screenshot of the panel open on a mission control page, answering about that log, with the chip naming the log context.

## Local staging note

The local three file compose stack is the staging environment. It runs the real
code against the real local database and the real configured provider, so both
screenshots are real behaviour, not a mock. No deploy follows this plan.

## Follow on plans

P2 write tools, P3 MCP write tools, P4 panel history and divider. They depend on
this plan because every one of them needs a chat turn that can exist without an
event log.
