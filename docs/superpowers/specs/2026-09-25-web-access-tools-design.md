# Spec: Web-Zugriff für den Ask AI Chatbot

Datum: 2026-09-25
Status: Entwurf
Basis: Referenz-Spec "Chat-Funktionen" (firmenwissen-chat), Chat seit 2026-09-24 gebaut (`feat/ask-ai-global-assistant`)

## Ziel

Der globale "Ask AI" Chatbot und der Log-Chat sollen Webseiten abrufen und Websuchen ausführen können. Das behebt die Lücke, dass der Chatbot externe Inhalte nicht kennt (beispielsweise Antwort: "ich habe keinen Web-Zugriff").

## Kontext im Code

Erkannt aus der bestehenden Architektur (Branch `feat/ask-ai-global-assistant`):

- Tool-Infrastruktur existiert: `backend/app/services/ai/chat_tools.py` mit OpenAI-Function-Katalog `CHAT_TOOL_SCHEMAS` + `run_tool()` + Runner-Dispatch `_RUNNERS`.
- LLM-Hilfsfunktionen in `backend/app/services/ai/llm.py`: `stream_with_tools()` (llm.py:1041), `call_with_tools()` (llm.py:768).
- Endpoints in `backend/app/api/ai.py`: `POST /ai/chat` (mit `use_tools`, Tool-Loop vorhanden), `POST /ai/system-chat` (ohne Tool-Loop).
- Konfiguration DB-first über `system_settings` (system_settings.py:85), Fallback env. Schlüssel liegen dort, z.B. `llm.api_key`.
- Frontend: `floatingAIChat.tsx` mit NDJSON-Stream-Client (`frontend/src/api/ai.ts`), Handler `ChatStreamHandlers`, Tool-Ergebnisse rendert `ToolResultRender`.
- Test: pytest, respx für httpx-Mocks in requirements.txt.

Dashboard: `/ai/system-chat` hat aktuell keinen Tool-Loop, nur `/ai/chat`.

## Anforderungen

1. **web_search(query)** (Tavily Search): Sucht im Web, liefert Antwort + Zitate als JSON.
2. **fetch_web(url)** (httpx + stdlib): Ruft eine Seite per URL ab, extrahiert Text, begrenzt Größe.
3. **Tool-Loop im system-chat**: `/ai/system-chat` nutzt `stream_with_tools`, gleiche NDJSON-Envelope und Handler wie `/ai/chat`.
4. **SSRF-Schutz**: `ipaddress.is_private` für IPv4 + IPv6, Blockade privater/loopback-Adressen, nicht-http-Schema abgelehnt.
5. **Kontingentschutz für Tavily**: Bei 429 Tool-Fehlertext + warning-Envelope, Chat bleibt nutzbar. Kein Crash.
6. Keine Provider-/Modellnamen im Frontend anzeigen (Bestehende Regel).

## Datenmodell

- `Message.sources`: Liste zitierter Quellen, JSONB (belegt für Web-Ergebnisse) oder null.
- Keine neue Tabelle nötig. Web-Ergebnisse laufen über `Message` wie andere Quellen.

### Quellen-Schema (extension, in `Message.sources`)

```json
[{"title": "...", "url": "...", "position": 1, "snippet": "..."}]
```

## Endpoints

```
POST /ai/system-chat        # bestehend, bekommt Tool-Loop
```

Kein neuer Endpoint. `web_search`/`fetch_web` laufen als Tools durch `stream_with_tools`.

Aktueller Stand (zu ändern): `ai_system_chat` (ai.py:606) nutzt `llm.stream(_SYSTEM_CHAT_PROMPT, ...)` direkt, ohne Tool-Loop. `SystemChatRequest` hat kein `use_tools`-Feld. Die Änderung führt den Tool-Loop wie in `/ai/chat` ein: `SystemChatRequest` um `use_tools: bool = True` erweitern, und im Stream-Pfad `stream_with_tools` mit `_TOOL_SYSTEM_PROMPT` (bzw. einem system-Chat-Pendant mit Web-Tools) verwenden. Envelope und Handler bleiben. Eindeutig: Stream-Pfad nutzt NUR `stream_with_tools`; Non-Stream-Pfad nutzt `llm.complete`, nicht `call_with_tools` (Anthropic-Format-Bruch).

**Tool-Integration (verbindlich, aus Code-Review):** Web-Tools NICHT über `_RUNNERS`/`run_tool` routen, weil `run_tool(name, args, df)` zwingend `runner(df, args)` aufruft und alle 7 bestehenden Runner an ein Event-Log-`df` gekoppelt sind; bei `df is None` (OCEL) greift `_tool_runner`-Closure mit "Tool unavailable", und system-chat hat nie ein `df`. Stattdessen: df-freie Runner-Funktionen `web_search(args) -> {data, render, summary}` und `fetch_web(args) -> {data, render, summary}` bauen (Signatur ohne `df`), `CHAT_TOOL_SCHEMAS` erweitern, und in `/ai/system-chat` eine Closure `tool_runner(name, args)` ohne df an `stream_with_tools` übergeben (Signatur akzeptiert `stream_with_tools(system, user, tools, tool_runner, ...)`, siehe llm.py:1041). Der `df`-gebundene `ai_chat`-Pfad bleibt unverändert.

### Chat-Endpoint (Frage/Antwort), Ablauf

1. Request: `{question}` (bestehendes Format von `/ai/system-chat`).
2. Bei Bedarf ruft der Tool-Loop `web_search(query)` bzw. `fetch_web(url)` auf.
3. Treffer als Quellen in den Prompt einbetten, Modell instruieren mit Quellen-Referenz.
4. LLM-Antwort als NDJSON-Stream senden, Envelope aus bestehender Pipeline.
5. Persistenz wie bestehend (User- und Assistant-Nachricht).

## Konfiguration

- `tavily.api_key` in DB `system_settings`, Fallback env `TAVILY_API_KEY`. Write-only bei Eingabe, nie in Logs/Komments.
- Grenzen als Konstanten in `chat_tools.py`:
  - Timeout 15s
  - max_bytes 1 MB
  - Text-Preview 8.000 Zeichen

## Grenzwerte

| Person | Grenzwert |
|---|---|
| Unauthentifizierte Web-Abrufe | max 100 pro Stunde (Anti-Rate-Limit, gegen Tavily-429) |
| fetch_web | Timeout 15s, max_bytes 1 MB |

## SSRF-Schutz (fetch_web)

- **Wiederverwendung, kein Neubau:** `backend/app/services/infra/url_guard.py` bietet bereits `validate_public_url(url, *, allow_schemes=...)` (Zeile 83). Es deckt exakt die geforderte Abdeckung ab: `ipaddress.is_private` (IPv4+IPv6), IMDS 169.254.169.254, Loopback, integer-Hostnamen. `fetch_web` ruft `validate_public_url(url)` auf, bevor abgerufen wird.
- HTTP-Aufruf mit `follow_redirects=False` (url_guard.py:16 weist das an): Ziel-URL validieren, dann holen; bei Redirect die neue URL erneut durch `validate_public_url` prüfen oder Redirect nicht folgen.
- Nur http/https-Schema (`allow_schemes={"http", "https"}`).
- Fehlertext "Zugriff verweigert" für blockierte Ziele, keine internen IPs/URLs im Fehlertext durchsickern.

## Tool-Details

### web_search (Tavily)

- POST `https://api.tavily.com/search`, `Content-Type: application/json`
- Auth im **Header**: `Authorization: Bearer <tavily.api_key>` (nicht im Body)
- Body: `{query, include_answer: true, max_results: 5}`
- Antwort: `{answer, results: [{title, url, content, score}]}`, `answer` nur gesetzt wenn `include_answer` angefordert
- Output für Tool: `{data: [...], render: "…", summary: "…"}`
- 429: Fehlertext "Such-Kontingent aufgebraucht" (warning-Envelope), ebenso 432 (Plan-Limit)

### fetch_web (httpx)

- GET auf Ziel-URL, Zeitlimit 15s, `max_bytes=1_000_000`.
- HTML zu Text via stdlib `html.parser` (kein bs4/trafilatura).
- Kürzung auf 8.000 Zeichen nach Extraktion.

## Frontend

- Keine neue Komponente. `ToolResultRender` (bestehend) zeigt Tool-Ergebnis (Titel + URL + Zusammenfassung).
- Tool-Status-Chip bleibt.
- Kein separater Web-Button, Tools aktivieren sich bei Bedarf durch Tool-Loop.

## Teststrategie

- pytest, respx mocks Tavily + httpx-Aufrufe, mock auf llm.stream/call.
- `test_web_search.py`: Tavily-Response geparst, 429 gemappt, `include_answer` eingebunden.
- `test_fetch_web.py`: SSRF-Blockade (127.0.0.1, 10.0.0.1, IPv6 ::1, metadata.localhost), Timeout, Größenlimit, HTML-Extraktion.
- `test_system_chat_tools.py`: `/ai/system-chat` führt Tool-Loop, End-to-End mit mock. `stream_with_tools` nutzt `AsyncOpenAI` intern über Lazy-Import, kein einfacher Funktions-Mock: Stattdessen auf Modulebene `llm._provider`/`llm._api_key` mocken bzw. `AsyncOpenAI` stubben, respx für die httpx-Serpapi/tavily-Aufrufe.
- Shared-Tools unverändert: keine Änderung an bestehenden Chat-Tools.

## Risiken

- Tavily 429: Tool-Fehlertext + warning, kein Chat-Crash (Covered).
- Modell wählt Web-Tool unnötig: Prompt-Heuristik (nur bei externer Info), Kontingentselbst-Regulation.
- SSRF: Blockliste nicht ausreichen, deshalb `ipaddress.is_private` (strengere Abdeckung als IP-Handliste).

## Nicht im Umfang (YAGNI)

- Keine Sucherkarte mit Thumbnail im Frontend.
- Kein Web-Verlauf im Chat, nur Antwort speichern.
- Kein konfigurierbarer Suchanbieter, Tavily fest.
- Kein bs4/trafilatura, stdlib-Extraktion reicht für öffentliche Seiten.

## Aufgaben für Implementierung

1. DB-Migration: keine benötigt (nur `system_settings`-Schlüssel).
2. Tool `web_search` als df-freier Runner (Signatur ohne df), Tavily-Client mit Authorization-Header.
3. Tool `fetch_web` als df-freier Runner, SSRF via `validate_public_url` aus `infra/url_guard.py`, `follow_redirects=False`.
4. `CHAT_TOOL_SCHEMAS` um `web_search` + `fetch_web` erweitern.
5. `/ai/system-chat`: `use_tools`-Feld, Tool-Loop-Closure ohne df, nur `stream_with_tools` im Stream-Pfad, `complete` im Non-Stream-Pfad.
6. Env-/DB-Setting `tavily.api_key`.
7. Tests `test_web_search.py`, `test_fetch_web.py`, `test_system_chat_tools.py`.
8. README/Env-Ergänzung: `${TAVILY_API_KEY}`, SerpAPI/Tavily-Notiz.