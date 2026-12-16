"""How the connection chooser groups and describes each connector type.

Kept apart from ``ConnectorMeta`` because it is presentation: the group a
type appears in, its one-line description, whether it needs the "pick a
table" step, and the process templates (credentials only, mapping preset).
Grouping and wording follow the ConnChoose design.
"""

from __future__ import annotations

GROUPS: dict[str, dict] = {
    "process_history": {
        "label": "Process history",
        "tag": "Full history",
        "note": "Every status change, so maps are complete.",
    },
    "business_system": {
        "label": "Business systems",
        "tag": "Current status only",
        "note": "Today we read each record as it is now; full history is on the way.",
    },
    "database": {
        "label": "Databases and warehouses",
        "tag": None,
        "note": "Pick a table or write a query, then map the columns.",
    },
    "generic": {
        "label": "Anything else",
        "tag": None,
        "note": "For systems not listed.",
    },
}
GROUP_ORDER = list(GROUPS)

# type id -> (group, label shown in the chooser, description)
TYPES: dict[str, tuple[str, str, str]] = {
    "jira": ("process_history", "Jira", "Issues and status changes"),
    "github": ("process_history", "GitHub", "Pull requests and issues"),
    "zendesk": ("process_history", "Zendesk", "Tickets and updates"),
    "shopify": ("process_history", "Shopify", "Orders and fulfilment"),
    "odoo": ("process_history", "Odoo", "Sales and purchase flows"),
    "sap": ("process_history", "SAP", "Change documents: every field change"),
    "servicenow": ("business_system", "ServiceNow", "Incidents and requests"),
    "salesforce": ("business_system", "Salesforce", "Opportunities and cases"),
    "workday": ("business_system", "Workday", "HR and finance records"),
    "coupa": ("business_system", "Coupa", "Requisitions and invoices"),
    "ariba": ("business_system", "Ariba", "Sourcing and procurement"),
    "oracle_fusion": ("business_system", "Oracle Fusion", "ERP records"),
    "postgresql": ("database", "PostgreSQL", "Host and password"),
    "mysql": ("database", "MySQL", "Host and password"),
    "sqlserver": ("database", "SQL Server", "Host and password"),
    "oracle": ("database", "Oracle", "Host and password"),
    "snowflake": ("database", "Snowflake", "Account and warehouse"),
    "bigquery": ("database", "BigQuery", "Service account file"),
    "api_endpoint": ("generic", "REST API", "URL, headers and a JSON path"),
    "csv_watch": ("generic", "CSV in a server folder", "Watches a folder for new files"),
}

# Types whose setup has a "pick a table or write a query" step.
NEEDS_PICK = frozenset({
    "postgresql", "mysql", "sqlserver", "oracle", "snowflake", "bigquery", "api_endpoint",
})

# Ready-made process templates: credentials only, the mapping is preset.
TEMPLATES: dict[str, dict] = {
    "jira": {
        "id": "jira_issue_lifecycle",
        "label": "Jira issue lifecycle",
        "description": "Created, in progress, in review, done: every status change per issue.",
        "preset_config": {},
        "preset_mapping": None,
    },
    "github": {
        "id": "github_pr_lifecycle",
        "label": "GitHub pull request lifecycle",
        "description": "Opened, reviewed, changes requested, merged.",
        "preset_config": {"event_type": "pull_requests"},
        "preset_mapping": None,  # filled from the connector's own default
    },
    "zendesk": {
        "id": "zendesk_ticket_lifecycle",
        "label": "Zendesk ticket lifecycle",
        "description": "New, open, pending, solved, with each agent hand-off.",
        "preset_config": {},
        "preset_mapping": None,
    },
    "shopify": {
        "id": "shopify_order_lifecycle",
        "label": "Shopify order lifecycle",
        "description": "Placed, paid, fulfilled, delivered, refunded.",
        "preset_config": {},
        "preset_mapping": None,
    },
}


def template_for(type_id: str, service=None) -> dict | None:
    """The template for a type, with its preset mapping filled in from the
    connector's default mapping when the table above leaves it open."""
    tpl = TEMPLATES.get(type_id)
    if tpl is None:
        return None
    out = dict(tpl)
    if service is not None:
        try:
            default = service.get_default_column_mapping(dict(tpl.get("preset_config") or {}))
        except Exception:
            default = None
        if default:
            out["preset_mapping"] = {k: v for k, v in default.items() if v}
    return out


def auth_fields(model) -> list[str]:
    """Config fields needed to connect: required ones and secrets, in the
    order the config model declares them."""
    if model is None:
        return []
    from app.services.connectors.config_schemas import _is_secret_annotation

    out = []
    for name, field in model.model_fields.items():
        key = field.alias or name
        if field.is_required() or _is_secret_annotation(field.annotation):
            out.append(key)
    return out
