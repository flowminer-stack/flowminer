# Audit inventory (2026-12-15)

Generated from the code and the running backend's OpenAPI schema on branch `feat/dashboard-overhaul` at 2070e88. Regenerate it rather than editing it by hand.

## UI routes (56)

`/login`, `/register`, `/activate`, `/dashboards/shared/:shareToken`, `/overview`, `/inbox`, `/projects`, `/projects/:projectId`, `/upload/:projectId`, `/process/:eventLogId`, `/variants/:eventLogId`, `/bottlenecks/:eventLogId`, `/drift/:eventLogId`, `/conformance/:eventLogId`, `/root-cause/:eventLogId`, `/dashboards`, `/dashboards/:dashboardId`, `/dotted-chart/:eventLogId`, `/social-network/:eventLogId`, `/rework/:eventLogId`, `/comparison/:eventLogId`, `/simulate/:eventLogId`, `/initiatives`, `/initiatives/:projectId`, `/sustainability/:eventLogId`, `/automation-roi/:eventLogId`, `/health/:eventLogId`, `/cases-at-risk/:eventLogId`, `/causal-map/:eventLogId`, `/pulse/:eventLogId`, `/process-city/:eventLogId`, `/benchmark`, `/benchmark/:projectId`, `/builder/:projectId`, `/animation/:eventLogId`, `/task-mining/:projectId`, `/mission-control/:eventLogId`, `/governance`, `/capability-map`, `/ocpm`, `/ocpm/:eventLogId`, `/alerts`, `/action-rules`, `/connectors`, `/templates`, `/settings`, `/admin/users`, `/admin/audit`, `/admin/usage`, `/lineage/:eventLogId`, `/kpis`, `/kpis/:projectId`, `/journeys/:projectId`, `/scheduled-reports/:projectId`, `/`, `*`

## Analysis hub views (18)

Performance Map, Temporal Profile, Perf Spectrum, Case Overlap, Batch Detection, Calendar, SLA / Timed Compliance, DECLARE Rules, Log Skeleton, Four-Eyes, Eventually-Follows, Case Clusters, Org Roles, SNA Networks, Agent Mining, Ask, SQL Sandbox, Feature Export

## Connectors (18)

api, ariba, bigquery, coupa, csv, database, github, jira, odoo, oracle_fusion, salesforce, sap, servicenow, shopify, snowflake, workday, xes, zendesk

## MCP tools (12)

list_event_logs, get_log_summary, get_kpis, get_bottlenecks, get_variants, get_rework, get_conformance, get_dfg, get_insights, list_dashboards, get_dashboard, ask_natural_language

## Dashboard widget types (17)

alerts_feed, area_chart, bar_chart, bottleneck_table, case_list, conformance_gauge, duration_histogram, kpi, line_chart, pie_chart, process_map, resource_workload, rework, text_note, trend, unknown, variant_list

## API operations (317), grouped by router

### `/` (1)

- `GET /`: Root

### `/health` (1)

- `GET /health`: Health Check

### `/health/ready` (1)

- `GET /health/ready`: Readiness Check

### `action-rules` (6)

- `GET /api/v1/action-rules`: List Rules
- `POST /api/v1/action-rules`: Create Rule
- `DELETE /api/v1/action-rules/{rule_id}`: Delete Rule
- `PUT /api/v1/action-rules/{rule_id}`: Update Rule
- `POST /api/v1/action-rules/{rule_id}/evaluate`: Evaluate Rule Endpoint
- `GET /api/v1/action-rules/{rule_id}/executions`: List Executions

### `ai` (9)

- `POST /api/v1/ai/agent/run`: Ai Agent Run
- `POST /api/v1/ai/chat`: Ai Chat
- `GET /api/v1/ai/chat-suggestions/{event_log_id}`: Ai Chat Suggestions
- `POST /api/v1/ai/explain`: Ai Explain
- `POST /api/v1/ai/explain-variant`: Ai Explain Variant
- `POST /api/v1/ai/extract-log`: Ai Extract Log
- `GET /api/v1/ai/narrate/{event_log_id}`: Ai Narrate
- `GET /api/v1/ai/suggest-best-practice/{event_log_id}`: Ai Suggest Best Practice
- `POST /api/v1/ai/text-to-bpmn`: Ai Text To Bpmn

### `alerts` (6)

- `GET /api/v1/alerts`: List Alerts
- `POST /api/v1/alerts`: Create Alert
- `DELETE /api/v1/alerts/{alert_id}`: Delete Alert
- `GET /api/v1/alerts/{alert_id}`: Get Alert
- `PUT /api/v1/alerts/{alert_id}`: Update Alert
- `POST /api/v1/alerts/{alert_id}/test`: Test Alert

### `analytics` (6)

- `GET /api/v1/analytics/agent-mining/{event_log_id}`: Agent Mining
- `POST /api/v1/analytics/benchmark`: Benchmark
- `GET /api/v1/analytics/calendar-heatmap/{event_log_id}`: Calendar Heatmap
- `POST /api/v1/analytics/sql-sandbox`: Sql Sandbox
- `POST /api/v1/analytics/sustainability`: Sustainability
- `POST /api/v1/analytics/text-to-widget`: Text To Widget

### `annotations` (7)

- `GET /api/v1/annotations`: List Annotations
- `POST /api/v1/annotations`: Create Annotation
- `DELETE /api/v1/annotations/{annotation_id}`: Delete Annotation
- `PATCH /api/v1/annotations/{annotation_id}/assign`: Assign Annotation
- `POST /api/v1/annotations/{annotation_id}/replies`: Reply To Annotation
- `POST /api/v1/annotations/{annotation_id}/resolve`: Resolve Annotation
- `POST /api/v1/annotations/{annotation_id}/unresolve`: Unresolve Annotation

### `api-keys` (3)

- `GET /api/v1/api-keys`: List Api Keys
- `POST /api/v1/api-keys`: Create Api Key
- `DELETE /api/v1/api-keys/{key_id}`: Revoke Api Key

### `audit-logs` (2)

- `GET /api/v1/audit-logs`: List Audit Logs
- `GET /api/v1/audit-logs/summary`: Audit Summary

### `auth` (20)

- `POST /api/v1/auth/activate`: Activate
- `POST /api/v1/auth/demo`: Demo Login
- `POST /api/v1/auth/forgot-password`: Forgot Password
- `POST /api/v1/auth/login`: Login
- `POST /api/v1/auth/login/json`: Login Json
- `POST /api/v1/auth/logout`: Logout
- `GET /api/v1/auth/me`: Read Current User
- `POST /api/v1/auth/mfa/disable`: Mfa Disable
- `POST /api/v1/auth/mfa/enroll`: Mfa Enroll
- `POST /api/v1/auth/mfa/verify`: Mfa Verify
- `POST /api/v1/auth/register`: Register
- `POST /api/v1/auth/reset-password`: Reset Password
- `POST /api/v1/auth/saml/acs`: Saml Acs
- `GET /api/v1/auth/saml/login`: Saml Login
- `GET /api/v1/auth/saml/status`: Saml Status
- `POST /api/v1/auth/send-verification`: Send Verification
- `POST /api/v1/auth/sso/callback`: Sso Callback
- `GET /api/v1/auth/sso/login`: Sso Login
- `GET /api/v1/auth/sso/status`: Sso Status
- `POST /api/v1/auth/verify-email`: Verify Email

### `bi` (7)

- `GET /api/v1/bi/activities`: Bi Activities
- `GET /api/v1/bi/bottlenecks`: Bi Bottlenecks
- `GET /api/v1/bi/cases`: Bi Cases
- `GET /api/v1/bi/events`: Bi Events
- `GET /api/v1/bi/statistics`: Bi Statistics
- `GET /api/v1/bi/tables`: List Bi Tables
- `GET /api/v1/bi/variants`: Bi Variants

### `case-tags` (4)

- `DELETE /api/v1/case-tags`: Delete Tags Bulk
- `GET /api/v1/case-tags`: List Tags
- `POST /api/v1/case-tags`: Create Tag
- `DELETE /api/v1/case-tags/{tag_id}`: Delete Tag

### `change-requests` (5)

- `GET /api/v1/change-requests`: List Change Requests
- `POST /api/v1/change-requests`: Create Change Request
- `POST /api/v1/change-requests/{cr_id}/approve`: Approve Change Request
- `POST /api/v1/change-requests/{cr_id}/reject`: Reject Change Request
- `POST /api/v1/change-requests/{cr_id}/submit`: Submit Change Request

### `competitive` (13)

- `GET /api/v1/competitive/activity-treemap/{event_log_id}`: Activity Treemap
- `GET /api/v1/competitive/app-team-heatmap/{event_log_id}`: App Team Heatmap
- `GET /api/v1/competitive/attribute-histogram/{event_log_id}`: Attribute Histogram
- `GET /api/v1/competitive/automation-candidates/{event_log_id}`: Automation Candidates
- `POST /api/v1/competitive/bpmn-q`: Bpmn Q
- `GET /api/v1/competitive/case-gantt/{event_log_id}`: Case Gantt
- `POST /api/v1/competitive/cohort-significance`: Cohort Significance
- `GET /api/v1/competitive/compliance-matrix/{event_log_id}`: Compliance Matrix
- `POST /api/v1/competitive/filter-expression`: Filter Expression
- `POST /api/v1/competitive/hierarchy`: Hierarchy
- `GET /api/v1/competitive/inter-app-graph/{event_log_id}`: Inter App Graph
- `GET /api/v1/competitive/variant-evolution/{event_log_id}`: Variant Evolution
- `POST /api/v1/competitive/whatif-bottleneck`: Whatif Bottleneck

### `compliance` (1)

- `POST /api/v1/compliance/timed-declare/{event_log_id}`: Check Timed Declare

### `connectors` (9)

- `GET /api/v1/connectors`: List Connectors
- `POST /api/v1/connectors`: Create Connector
- `GET /api/v1/connectors/registry`: List Connector Registry
- `DELETE /api/v1/connectors/{connector_id}`: Delete Connector
- `GET /api/v1/connectors/{connector_id}`: Get Connector
- `PUT /api/v1/connectors/{connector_id}`: Update Connector
- `GET /api/v1/connectors/{connector_id}/schema`: Get Connector Schema
- `POST /api/v1/connectors/{connector_id}/sync`: Sync Connector
- `POST /api/v1/connectors/{connector_id}/test`: Test Connector

### `dashboard-data` (4)

- `GET /api/v1/dashboard-data/filter-options`: Get Filter Options
- `POST /api/v1/dashboard-data/shared/{share_token}/widgets/{widget_id}`: Get Shared Widget Data
- `GET /api/v1/dashboard-data/sources`: List Sources
- `POST /api/v1/dashboard-data/widget`: Get Widget Data

### `dashboards` (8)

- `GET /api/v1/dashboards`: List Dashboards
- `POST /api/v1/dashboards`: Create Dashboard
- `POST /api/v1/dashboards/from-template`: Create Dashboard From Template
- `GET /api/v1/dashboards/shared/{share_token}`: Get Shared Dashboard
- `GET /api/v1/dashboards/templates`: Get Dashboard Templates
- `DELETE /api/v1/dashboards/{dashboard_id}`: Delete Dashboard
- `GET /api/v1/dashboards/{dashboard_id}`: Get Dashboard
- `PUT /api/v1/dashboards/{dashboard_id}`: Update Dashboard

### `demo` (1)

- `GET /api/v1/demo/status`: Demo Status

### `etl` (6)

- `GET /api/v1/etl`: List Pipelines
- `POST /api/v1/etl`: Create Pipeline
- `DELETE /api/v1/etl/{pipeline_id}`: Delete Pipeline
- `PUT /api/v1/etl/{pipeline_id}`: Update Pipeline
- `POST /api/v1/etl/{pipeline_id}/execute`: Execute Pipeline Endpoint
- `POST /api/v1/etl/{pipeline_id}/preview`: Preview Pipeline

### `event-logs` (10)

- `GET /api/v1/event-logs`: List Event Logs
- `POST /api/v1/event-logs/upload`: Upload Event Log
- `DELETE /api/v1/event-logs/{event_log_id}`: Delete Event Log
- `GET /api/v1/event-logs/{event_log_id}`: Get Event Log
- `POST /api/v1/event-logs/{event_log_id}/column-mapping`: Set Column Mapping
- `GET /api/v1/event-logs/{event_log_id}/download`: Download Event Log
- `GET /api/v1/event-logs/{event_log_id}/export/xes`: Export Event Log Xes
- `GET /api/v1/event-logs/{event_log_id}/preview`: Preview Event Log
- `POST /api/v1/event-logs/{event_log_id}/repair-timestamps`: Apply Timestamp Repair
- `GET /api/v1/event-logs/{event_log_id}/repair-timestamps/preview`: Preview Timestamp Repair

### `governance` (13)

- `GET /api/v1/governance/capabilities`: List Capabilities
- `POST /api/v1/governance/capabilities`: Create Capability
- `DELETE /api/v1/governance/capabilities/{cap_id}`: Delete Capability
- `PUT /api/v1/governance/capabilities/{cap_id}`: Update Capability
- `GET /api/v1/governance/entries`: List Entries
- `POST /api/v1/governance/entries`: Create Entry
- `DELETE /api/v1/governance/entries/{entry_id}`: Delete Entry
- `PUT /api/v1/governance/entries/{entry_id}`: Update Entry
- `GET /api/v1/governance/entries/{entry_id}/history`: Entry History
- `POST /api/v1/governance/entries/{entry_id}/promote`: Promote Entry
- `GET /api/v1/governance/log-versions`: List Log Versions
- `POST /api/v1/governance/log-versions`: Create Log Version
- `DELETE /api/v1/governance/log-versions/{version_id}`: Delete Log Version

### `initiatives` (7)

- `GET /api/v1/initiatives`: List Initiatives
- `POST /api/v1/initiatives`: Create Initiative
- `GET /api/v1/initiatives/summary/{project_id}`: Initiative Summary
- `GET /api/v1/initiatives/value-calculators`: List Value Calculators
- `DELETE /api/v1/initiatives/{initiative_id}`: Delete Initiative
- `PUT /api/v1/initiatives/{initiative_id}`: Update Initiative
- `POST /api/v1/initiatives/{initiative_id}/measure`: Measure Initiative

### `journeys` (5)

- `GET /api/v1/journeys`: List Journeys
- `POST /api/v1/journeys`: Create Journey
- `DELETE /api/v1/journeys/{journey_id}`: Delete Journey
- `GET /api/v1/journeys/{journey_id}`: Get Journey
- `PUT /api/v1/journeys/{journey_id}`: Update Journey

### `kpis` (5)

- `GET /api/v1/kpis`: List Kpis
- `POST /api/v1/kpis`: Create Kpi
- `DELETE /api/v1/kpis/{kpi_id}`: Delete Kpi
- `PUT /api/v1/kpis/{kpi_id}`: Update Kpi
- `POST /api/v1/kpis/{kpi_id}/compute`: Compute Kpi

### `lineage` (1)

- `GET /api/v1/lineage/{event_log_id}`: Event Log Lineage

### `log-builder` (5)

- `POST /api/v1/log-builder/build`: Build
- `POST /api/v1/log-builder/suggest-mapping`: Suggest Mapping Endpoint
- `GET /api/v1/log-builder/templates`: List Templates
- `GET /api/v1/log-builder/templates/{recipe_id}`: Get Template
- `POST /api/v1/log-builder/upload-raw`: Upload Raw

### `mining` (62)

- `GET /api/v1/mining/activity-detail/{event_log_id}/{activity_name}`: Get Activity Detail
- `GET /api/v1/mining/batches/{event_log_id}`: Get Batches
- `GET /api/v1/mining/bottlenecks/{event_log_id}`: Get Bottlenecks
- `GET /api/v1/mining/case-overlap/{event_log_id}`: Get Case Overlap
- `GET /api/v1/mining/cases/{event_log_id}`: Get Cases
- `GET /api/v1/mining/cases/{event_log_id}/{case_id}`: Get Case Detail
- `GET /api/v1/mining/causal-dag/{event_log_id}`: Get Causal Dag
- `POST /api/v1/mining/cluster-dbscan/{event_log_id}`: Cluster Log Dbscan
- `POST /api/v1/mining/cluster/{event_log_id}`: Cluster Log
- `POST /api/v1/mining/compare`: Compare Process
- `GET /api/v1/mining/conformance/{event_log_id}`: Check Conformance
- `GET /api/v1/mining/conformance/{event_log_id}/pdf`: Conformance Pdf
- `GET /api/v1/mining/conformance/{event_log_id}/stochastic`: Check Stochastic Conformance
- `GET /api/v1/mining/counterfactual/{event_log_id}`: Get Counterfactual
- `GET /api/v1/mining/dcr-rules/{event_log_id}`: Dcr Rules
- `GET /api/v1/mining/decision-rules/{event_log_id}`: Decision Rules
- `GET /api/v1/mining/decision-rules/{event_log_id}/dmn`: Decision Rules Dmn
- `GET /api/v1/mining/declare/{event_log_id}`: Get Declare
- `GET /api/v1/mining/digital-twin/{event_log_id}`: Digital Twin
- `POST /api/v1/mining/discover`: Discover Process
- `GET /api/v1/mining/discover-correlation/{event_log_id}`: Discover Correlation
- `GET /api/v1/mining/discover-ilp/{event_log_id}`: Discover Ilp
- `GET /api/v1/mining/dotted-chart/{event_log_id}`: Get Dotted Chart
- `GET /api/v1/mining/drift/{event_log_id}`: Get Drift
- `GET /api/v1/mining/edges/{event_log_id}`: Get Edge Stats
- `GET /api/v1/mining/efg/{event_log_id}`: Get Efg
- `GET /api/v1/mining/export-bpmn/{event_log_id}`: Export Bpmn
- `GET /api/v1/mining/export/{event_log_id}/csv`: Export Csv
- `GET /api/v1/mining/export/{event_log_id}/excel`: Export Excel
- `GET /api/v1/mining/features/{event_log_id}`: Get Features
- `GET /api/v1/mining/filter-options/{event_log_id}`: Get Filter Options
- `POST /api/v1/mining/four-eyes/{event_log_id}`: Check Four Eyes
- `GET /api/v1/mining/insights/{event_log_id}`: Get Insights
- `GET /api/v1/mining/log-skeleton/{event_log_id}`: Get Log Skeleton
- `POST /api/v1/mining/ltl-check/{event_log_id}`: Ltl Check
- `GET /api/v1/mining/org-roles/{event_log_id}`: Get Org Roles
- `GET /api/v1/mining/performance-dfg/{event_log_id}`: Get Performance Dfg
- `GET /api/v1/mining/performance-spectrum/{event_log_id}`: Get Performance Spectrum
- `GET /api/v1/mining/predict/cases-at-risk/{event_log_id}`: Predict Cases At Risk
- `GET /api/v1/mining/predict/explain/{event_log_id}/{case_id}`: Predict Explain
- `GET /api/v1/mining/predict/model-health/{event_log_id}`: Predict Model Health
- `GET /api/v1/mining/predict/next-activity/{event_log_id}`: Predict Next Activity
- `GET /api/v1/mining/predict/outcome/{event_log_id}`: Predict Outcome
- `GET /api/v1/mining/predict/remaining-time/{event_log_id}`: Predict Remaining Time
- `GET /api/v1/mining/predict/suffix/{event_log_id}`: Predict Suffix
- `GET /api/v1/mining/quality/{event_log_id}`: Get Data Quality
- `GET /api/v1/mining/queue-mining/{event_log_id}`: Get Queue Mining
- `GET /api/v1/mining/report/{event_log_id}`: Generate Report
- `GET /api/v1/mining/rework/{event_log_id}`: Get Rework
- `GET /api/v1/mining/root-cause/{event_log_id}`: Get Root Causes
- `POST /api/v1/mining/simulate`: Simulate Process
- `GET /api/v1/mining/simulate/des-params/{event_log_id}`: Get Des Params
- `POST /api/v1/mining/simulate/des/{event_log_id}`: Run Des Simulation
- `POST /api/v1/mining/simulate/monte-carlo`: Simulate Monte Carlo
- `GET /api/v1/mining/sna/{event_log_id}`: Get Sna
- `GET /api/v1/mining/social-network/{event_log_id}`: Get Social Network
- `GET /api/v1/mining/staff-assignment/{event_log_id}`: Staff Assignment
- `GET /api/v1/mining/statistics/{event_log_id}`: Get Statistics
- `GET /api/v1/mining/summary/{event_log_id}`: Get Summary
- `GET /api/v1/mining/temporal-profile/{event_log_id}`: Get Temporal Profile
- `GET /api/v1/mining/timeline/{event_log_id}`: Get Timeline
- `GET /api/v1/mining/variants/{event_log_id}`: Get Variants

### `ocel` (20)

- `POST /api/v1/ocel/convert/{event_log_id}`: Convert Event Log To Ocel
- `POST /api/v1/ocel/upload`: Upload Ocel
- `GET /api/v1/ocel/{ocel_id}/activity-object-types`: Get Activity Object Types
- `GET /api/v1/ocel/{ocel_id}/connected-components`: Get Connected Components
- `GET /api/v1/ocel/{ocel_id}/discover`: Discover Ocdfg
- `GET /api/v1/ocel/{ocel_id}/features/{object_type}`: Get Ocel Features
- `POST /api/v1/ocel/{ocel_id}/flatten/{object_type}`: Flatten Ocel
- `GET /api/v1/ocel/{ocel_id}/improvement-report`: Get Ocpm Improvement Report
- `POST /api/v1/ocel/{ocel_id}/improvement-report/explain`: Explain Improvement Finding
- `POST /api/v1/ocel/{ocel_id}/improvement-report/narrate`: Narrate Improvement Report
- `GET /api/v1/ocel/{ocel_id}/insights`: Get Ocel Insights
- `GET /api/v1/ocel/{ocel_id}/object-interactions`: Get Object Interactions
- `GET /api/v1/ocel/{ocel_id}/object-lifecycle`: Get Object Lifecycle
- `GET /api/v1/ocel/{ocel_id}/objects-graph`: Get Objects Graph
- `GET /api/v1/ocel/{ocel_id}/oc-petri-net`: Get Oc Petri Net
- `GET /api/v1/ocel/{ocel_id}/opera-performance`: Get Opera Performance
- `GET /api/v1/ocel/{ocel_id}/report`: Generate Ocel Report
- `POST /api/v1/ocel/{ocel_id}/state-aware`: Ocel State Aware
- `GET /api/v1/ocel/{ocel_id}/summary`: Get Ocel Summary
- `GET /api/v1/ocel/{ocel_id}/temporal-summary`: Get Temporal Summary

### `overview` (2)

- `GET /api/v1/overview`: Get Overview
- `GET /api/v1/overview/metrics`: Get Overview Metrics

### `privacy` (2)

- `GET /api/v1/privacy/{project_id}`: Get Privacy Config
- `PUT /api/v1/privacy/{project_id}`: Update Privacy Config

### `projects` (8)

- `GET /api/v1/projects`: List Projects
- `POST /api/v1/projects`: Create Project
- `POST /api/v1/projects/import`: Import Project
- `POST /api/v1/projects/seed-sample`: Seed Sample Project
- `DELETE /api/v1/projects/{project_id}`: Delete Project
- `GET /api/v1/projects/{project_id}`: Get Project
- `PUT /api/v1/projects/{project_id}`: Update Project
- `GET /api/v1/projects/{project_id}/export`: Export Project

### `scheduled-reports` (6)

- `GET /api/v1/scheduled-reports`: List Reports
- `POST /api/v1/scheduled-reports`: Create Report
- `DELETE /api/v1/scheduled-reports/{report_id}`: Delete Report
- `GET /api/v1/scheduled-reports/{report_id}`: Get Report
- `PUT /api/v1/scheduled-reports/{report_id}`: Update Report
- `POST /api/v1/scheduled-reports/{report_id}/send`: Trigger Send

### `scorecards` (3)

- `POST /api/v1/scorecards/cost-of-quality/{event_log_id}`: Cost Of Quality
- `POST /api/v1/scorecards/dp-benchmark`: Dp Benchmark
- `GET /api/v1/scorecards/export-workflow/{event_log_id}`: Export Workflow

### `search` (1)

- `GET /api/v1/search`: Search

### `streaming` (2)

- `POST /api/v1/streaming/ingest/{event_log_id}`: Ingest Event
- `GET /api/v1/streaming/live-kpis/{event_log_id}`: Get Live Kpis

### `system` (1)

- `GET /api/v1/system/version`: Version

### `system-settings` (3)

- `GET /api/v1/system-settings/health`: Get System Health
- `GET /api/v1/system-settings/llm`: Get Llm Config
- `PUT /api/v1/system-settings/llm`: Update Llm Config

### `task-mining` (7)

- `POST /api/v1/task-mining/cross-link`: Cross Link Patterns To Process
- `POST /api/v1/task-mining/mine`: Mine
- `GET /api/v1/task-mining/patterns`: List Patterns
- `GET /api/v1/task-mining/recordings`: List Recordings
- `POST /api/v1/task-mining/recordings`: Create Recording
- `POST /api/v1/task-mining/recordings/{recording_id}/end`: End Recording
- `POST /api/v1/task-mining/recordings/{recording_id}/events`: Ingest Events

### `tasks` (6)

- `GET /api/v1/tasks`: List Tasks
- `POST /api/v1/tasks`: Create Task
- `GET /api/v1/tasks/summary`: Tasks Summary
- `DELETE /api/v1/tasks/{task_id}`: Delete Task
- `GET /api/v1/tasks/{task_id}`: Get Task
- `PATCH /api/v1/tasks/{task_id}`: Update Task

### `teams` (7)

- `GET /api/v1/teams`: List Teams
- `POST /api/v1/teams`: Create Team
- `DELETE /api/v1/teams/{team_id}`: Delete Team
- `PUT /api/v1/teams/{team_id}`: Update Team
- `GET /api/v1/teams/{team_id}/members`: List Members
- `POST /api/v1/teams/{team_id}/members`: Add Member
- `DELETE /api/v1/teams/{team_id}/members/{user_id}`: Remove Member

### `templates` (5)

- `GET /api/v1/templates`: List Templates
- `POST /api/v1/templates`: Create Template
- `POST /api/v1/templates/install-from-url`: Install Template From Url
- `POST /api/v1/templates/seed`: Seed Templates
- `GET /api/v1/templates/{template_id}`: Get Template

### `usage` (2)

- `GET /api/v1/usage`: Usage Summary
- `GET /api/v1/usage/export`: Export Usage Csv

### `users` (10)

- `GET /api/v1/users`: List Users
- `GET /api/v1/users/me`: Get Me
- `PATCH /api/v1/users/me`: Update Me
- `POST /api/v1/users/me/change-password`: Change My Password
- `DELETE /api/v1/users/{user_id}`: Deactivate User
- `GET /api/v1/users/{user_id}`: Get User
- `PUT /api/v1/users/{user_id}`: Update User
- `DELETE /api/v1/users/{user_id}/permanent`: Delete User
- `PUT /api/v1/users/{user_id}/role`: Update User Role
- `PUT /api/v1/users/{user_id}/status`: Toggle User Status

### `versions` (4)

- `GET /api/v1/versions/detail/{version_id}`: Get Version
- `POST /api/v1/versions/restore/{version_id}`: Restore Version
- `POST /api/v1/versions/snapshot`: Create Snapshot
- `GET /api/v1/versions/{entity_type}/{entity_id}`: List Versions

