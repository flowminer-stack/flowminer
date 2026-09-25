# Spec: Ask AI as a global assistant

Date: 2026-09-24
Status: agreed (six operator decisions recorded below)

## Problem

Ask AI is already global in the UI. `frontend/src/components/Layout/Header.tsx`
calls itself "the single global entry point for the AI chat", and
`frontend/src/components/Layout/Layout.tsx` mounts `FloatingAIChat` once for the
whole application. The panel is not the limitation.

The limitation is context. `FloatingAIChat` reads the event log id out of the
URL (`eventLogIdFromPath`, `FloatingAIChat.tsx:78`). When no id is present the
panel renders a hint instead of a conversation (`FloatingAIChat.tsx:165`). The
backend cannot answer either: all four AI routes require an event log, and
`ChatRequest.event_log_id` is a mandatory `UUID`. The tool catalogue in
`app/services/ai/chat_tools.py` is case based, so every tool needs a dataframe.

Result: the assistant is available everywhere but can only speak about one
event log, and only while that log is open.

A second, independent defect: the operator cannot tell whether the configured
model actually works. `llm.complete()` swallows every provider exception and
falls back to `_null_complete` (templated text), and `is_llm_configured()` only
checks that an API key string exists. A wrong key therefore looks like a
working setup that produces odd answers, and there is no test action anywhere
in the UI.

## Goal

Ask AI answers at any time, on any page, about either the open event log or the
system as a whole. The configured model reports its true state, and a wrong key
is visible as an error instead of a silent templated answer.

## Operator decisions

| # | Question | Decision |
|---|---|---|
| 1 | Scope of the assistant | System information plus actions |
| 2 | Write safety | Tiered: reversible runs directly, irreversible or outgoing needs a confirmation card, everything audited |
| 3 | MCP rights | MCP also gets write tools |
| 4 | Model check | Test button plus a live green/red status |
| 5 | Panel context | Follows the page, falls back to the system, with a visible chip |
| 6 | Conversation history | One thread with a context change divider and a New chat button |

## Delivery split

Five independent subsystems. Each plan produces working software on its own.

| Plan | Content | Delivers |
|---|---|---|
| P0 `ai-model-health` | `llm.probe()`, test endpoint, test button and live status | Decision 4 |
| P1 `ask-ai-global-assistant` | System context, system read tools, system chat route, panel fallback and chip | Decisions 1 (read half) and 5 |
| P2 write tools | Tiered write tools, confirmation card, audit entries | Decisions 1 (write half) and 2 |
| P3 MCP write | Write tools for MCP with an explicit `confirm` argument | Decision 3 |
| P4 panel polish | Context change divider, New chat button, history persistence | Decision 6 |

P0 and P1 together satisfy the operator's stated goal: the chatbot is available
whenever it is clicked, and the model in Settings is genuinely online.

## Constraints

- No new dependency for the assistant.
- Reuse the existing streaming tool loop (`llm.stream_with_tools`) instead of
  building a second one.
- Reuse the existing tool envelope (`data`, `render`, `summary`, `error`) so the
  panel renders system answers with the widgets it already has.
- No branding, matrix, score or database table changes in P0 and P1.
- Every write path in P2 and P3 writes an audit entry naming the acting user.

## Known technical facts this spec relies on

- SQLAlchemy 2.1 resolves `postgresql://` to psycopg v3, so the local compose
  stack needs `docker-compose.local-patch.yml` to force `psycopg2`. Unrelated to
  this feature but required for any local run.
- `mcp` is pinned to `mcp>=1,<2` in `backend/requirements.txt` because
  `app/mcp/server.py` uses the decorator API that was removed in 2.x.
- The local stack starts only with the three file command:
  `docker compose -f docker-compose.yml -f docker-compose.localhost.yml -f docker-compose.local-patch.yml up -d`

## Out of scope

- Reworking the three separate tool catalogues into one registry. P1 adds a
  system catalogue beside the existing ones; P3 may unify them if duplication
  becomes real cost.
- Intent routing that guesses whether the user means the log or the system. The
  active context is explicit and visible in the chip.
