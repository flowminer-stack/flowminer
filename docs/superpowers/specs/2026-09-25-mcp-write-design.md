# Spec: P3 MCP-Write, vollen Schreibzugriff über den FlowMiner-MCP-Server

Datum: 2026-09-25
Status: Design genehmigt
Basis: Mutter-Spec `2026-09-24-ask-ai-global-assistant.md`, Entscheidung 3 (MCP gets write tools) und P3 (Write tools for MCP with explicit confirm argument)

## Problem

Der MCP-Server in `backend/app/mcp/server.py` kann heute nur lesen. Alle neun Tools rufen ausschließlich `mining_engine.*` auf und liefern Auswertungen. Eine externer KI-Client kann über MCP nichts anlegen, nichts ändern, nichts löschen, keinen Run auslösen. Der eingebaute Chat (Ask AI) bekommt laut Mutter-Spec in P2 Schreibwerkzeuge mit Bestätigungskarte, P3 stellt dieselben Fähigkeiten dem MCP zur Verfügung, mit einem expliziten `confirm`-Argument statt der Karte, und schreibt jede Aktion ins Audit-Protokoll.

## Ziel

Der MCP-Server erhält neben den neun Lese-Tools Schreibwerkzeuge in vier Gruppen: Event-Logs verwalten, Projekte verwalten, Aktionen/Runs ausführen, Alerts/Tasks/Regeln verwalten. Jede unumkehrbare oder ausgehende Aktion verlangt `confirm: true` vom Client und wird ins Audit-Protokoll geschrieben. Dieselbe Zugriffskontrolle wie im REST-Stack gilt: ein Tool wirkt nur auf Daten, die der gebundene `_ctx.user` sehen darf.

## Architektur

Erweiterung der bestehenden Datei `backend/app/mcp/server.py` (Ansatz A). Kein neues Modul, kein HTTP-Endpoint.

Jeder Write-Handler folgt strikt dieser Reihenfolge:

1. **Confirm-Guard**: Ist das Tool als pflicht-bestätigt markiert (siehe Tabelle), wird ohne `confirm is True` keine Aktion ausgeführt. Antwort ist ein Fehlertext mit `requires_confirm: true`.
2. **Zugriffskontrolle**: wie `_load_df`, über `_ctx.user` und die bestehenden Helfer (`assert_project_access`, `_user_can_access_project`).
3. **Schreiboperation**: ruft die bestehende Service-/DB-Logik der REST-Router auf, nichts neu erfunden.
4. **Audit**: `await _persist_audit_entry(user_id=_ctx.user.id, ip=None, user_agent="flowminer-mcp", method="MCP", path=f"mcp/{tool_name}", status_code=200, resource_type=..., resource_id=..., payload_snapshot={Werte})`.
5. **Read-back**: Der Handler gibt die geschriebenen Werte zurück (ermittelt per `db.get`/`db.refresh`), nicht nur eine Erfolgsmeldung.

### Audit

Wiederverwendung von `app/services/infra/audit.py::_persist_audit_entry`. Die Funktion läuft in eigener Session und kompensiert Fehler selbst, bricht nie den Tool-Aufruf. Der HTTP-Middleware-Pflicht entgeht der MCP, weil er kein HTTP durchläuft, daher ist der explizite Aufruf pro Tool zwingend und deckt P3 (jede Aktion im Audit) ab.

## Neue Tools

### Lese-Helfer (1 Tool)

| Tool | Args | Rückgabe |
|---|---|---|
| `list` | `kind` aus {projects, pipelines, connectors, change_requests, scheduled_reports, alerts, tasks} | Liste `{id, name}` (bei reports/emails zusätzlich relevantes Feld), gefiltert auf `_ctx.user` |

Notwendig, weil ein KI-Client ohne `project_id`/`pipeline_id` keinen Write ausführen kann. Ein Generikum statt sieben `list_*`-Tools.

### Gruppe Event-Logs (3 Tools)

| Tool | Args | Confirm-Pflicht |
|---|---|---|
| `create_event_log` | `name`, `project_id`, `csv_content` (CSV als String) | nein, reversibel |
| `update_event_log_columns` | `event_log_id`, case/activity/timestamp/resource/cost-Spalte | nein, reversibel (bestehende Route `POST /{id}/column-mapping`) |
| `delete_event_log` | `event_log_id`, `confirm` | **ja**, unreversibel |

Hinweis: Es gibt keine `rename_event_log`-Route im Backend. „Update" für ein Event-Log ist die Spaltenzuordnung (`column-mapping`), deshalb ist `update_event_log_columns` statt `rename` vorgesehen. Bei Bedarf später zusätzlich `EventLog.name` direkt schreibbar.

### Gruppe Projekte (3 Tools)

| Tool | Args | Confirm-Pflicht |
|---|---|---|
| `create_project` | `name`, `description` optional | nein |
| `rename_project` | `project_id`, `name` | nein |
| `delete_project` | `project_id`, `confirm` | **ja**, unreversibel |

### Gruppe Aktionen/Runs (5 Tools)

| Tool | Args | Confirm-Pflicht |
|---|---|---|
| `run_etl_pipeline` | `pipeline_id`, `event_log_id` | nein, baut neu auf |
| `sync_connector` | `connector_id` | nein, nur DB-Write + Celery-Task, kein externer Versand |
| `submit_change_request` | `cr_id` | nein |
| `approve_change_request` | `cr_id`, `confirm` | **ja**, Governance |
| `reject_change_request` | `cr_id`, `reason` optional, `confirm` | **ja**, Governance |
| `send_scheduled_report` | `report_id`, `confirm` | **ja**, sendet ausgehende Mail |
| `test_alert` | `alert_id`, `confirm` | **ja**, sendet SMTP/Webhook/Slack/Teams (nur `in_app` no-op) |

### Gruppe Alerts/Tasks/Regeln/Anmerkungen (4+ Tools)

| Tool | Args | Confirm-Pflicht |
|---|---|---|
| `create_alert`, `update_alert`, `delete_alert` | Ids plus Felder laut Router | delete: **ja** |
| `test_alert` | `alert_id`, `confirm` | **ja**, sendet aus (siehe Aktionen-Tabelle) |
| `create_task`, `update_task`, `delete_task` | Ids plus Felder laut Router | delete: **ja** |
| `check_timed_declare` | `event_log_id`, `constraints` (Liste von TimedConstraint) | nein, reine Berechnung, persistiert nichts |
| `create_annotation` | `project_id`, `event_log_id`, `content`, optional activity/edge | nein |
| `create_case_tag` | `event_log_id`, `case_id`, `tag`, optional color/note | nein |

## Sicherheit und Zugriffskontrolle

- `confirm` ist nur bei pflicht-bestätigten Tools erzwingend. Bei `send_scheduled_report`, `sync_connector`, `approve/reject_change_request` und allen `delete_*` ist `confirm: true` ohne Alternative.
- `approve_change_request` übernimmt die serverseitige Reviewer-Prüfung aus `change_requests.py` (nur gelistete Reviewer oder Admin). Sie ist unabhängig vom `confirm`-Argument.
- Alle Tool-Aufrufe wirken im Kontext des aus `FLOWMINER_MCP_USER_EMAIL` gebundenen Users, nie als System-Admin. Admin-Pflicht-Aktionen bleiben gesperrt, wenn der User kein Admin ist.
- Keine Provider- oder Modellnamen im Rückgabetext.

## Klärungsbedarf im Implementierungsplan (Signaturen noch aufzulösen)

Die Signatur-Recherche ist abgeschlossen (2026-09-25, Subagent-Bericht). Ergebnis:

- `sync_connector` braucht **kein** confirm (nur DB-Write + Celery). Die Sync-Logik hat keinen gemeinsamen Helper; Bausteine `decrypt_connector_config`, `service.fetch_data`, `compute_since`, `next_sync_state` sind importierbar. Der Handler portiert die Synclogik (ca. 40 Zeilen) oder ruft die Celery-Task synchron auf.
- `test_alert` und `send_scheduled_report` sind **confirm-pflichtig** (versenden extern).
- `check_timed_declare` aus `compliance.py` berechnet nur, persistiert nichts. In dieser Spec als Analyse-Tool geführt (kein confirm).
- Es gibt keine `rename_event_log`-Route, daher `update_event_log_columns` (bestehende Route `POST /{id}/column-mapping`).
- Auth-Helfer aus `app/api/deps.py` sind mit `(db, _ctx.user)` direkt aufrufbar: `assert_project_access`, `assert_event_log_access`, `_user_can_access_project`. Enums aus `app/models/alert.py`, `app/models/task.py`.

## Out of Scope (YAGNI)

- P2 Chat-Write-Tools (Bestätigungskarte im eingebauten Chat). Wird separat gebaut.
- Web-Zugriff für den Chat (separate Spec `2026-09-25-web-access-tools-design.md`).
- Vereinheitlichung der Tool-Kataloge in einen Registry. Erst wenn Duplikation reale Kosten erzeugt.
- Konfigurierbare `confirm`-Schwellen.

## Testing

- pytest je Tool-Gruppe:
  - Confirm-Guard: pflicht-Tool ohne `confirm` liefert `requires_confirm`-Fehler und schreibt nichts; mit `confirm` führt es aus.
  - Audit-Eintrag: nach erfolgreichem Write existiert ein `AuditLog`-Row mit `method="MCP"`, `resource_type`, `resource_id`, `user_email` des gebundenen Users.
  - Zugriffskontrolle: fremdes Projekt wird abgelehnt.
- Staging-Pflicht: Lokaler Stack (alle sechs Container up) für den JSON-RPC-Handshake per `docker exec -i`, inklusive eines echten Write-Zyklus (Projekt anlegen, Projekt löschen) und einem `send_scheduled_report`-Abbruch ohne `confirm`.

## Commit

Design-Spec und Implementierung folgen dem Mutter-Repo-Gitflow. Commits englisch, mit `Co-Authored-By: Claude Opus 4.6 <noreply@anthropic.com>`.