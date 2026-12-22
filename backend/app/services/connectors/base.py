"""
Abstract base class + self-registration registry for data-source connectors.

Every connector (CSV, XES, Database, SAP, …) implements ``BaseConnector``. A
connector that declares a ``meta`` class attribute is *auto-registered* under
each of its ids the moment its module is imported — there is no central
if/elif dispatcher to keep in sync. The package ``__init__`` imports every
connector module so the registry is fully populated; ``get_connector_class``
and ``validate_registry`` (in this package's ``__init__``) read from it.

This is the structural fix for the "dynamics365" class of bug: a connector
either exists as one registered artifact (enum value + meta + class) or it does
not exist at all — divergence is caught by ``validate_registry`` at boot.
"""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from datetime import datetime
from typing import ClassVar

from pydantic import BaseModel, Field, model_validator

logger = logging.getLogger(__name__)


class EmptyResultError(ValueError):
    """The fetch worked but the source had no rows to return.

    A connector raises this instead of a plain ValueError when it finds
    nothing. On an incremental sync it means nothing changed since the last
    one, and the run succeeds without touching the log. It is a ValueError,
    so callers that show ValueError messages keep doing so."""


class ConnectorMeta(BaseModel):
    """Declarative metadata — the single source of truth for a connector's
    identity, UI presentation, and capabilities.

    ``id`` must equal a ``ConnectorType`` enum value. A connector that serves
    several enum values (the database connector covers postgresql / mysql /
    sqlserver / oracle) lists them in ``variants`` (id -> display label); the
    registry then maps every variant id to the same class.
    """

    id: str = Field(..., description="Primary ConnectorType value served")
    label: str
    category: str = "other"  # db|warehouse|file|api|itsm|crm|erp|procurement|hcm|devops|other
    mapping_mode: str = "manual"  # auto | manual | none — drives the UI column-mapping step
    supports_incremental: bool = False
    # False if the connector intentionally yields a raw table rather than an
    # event log (none today). Auto-mapped connectors with this True must declare
    # a default case/activity/timestamp mapping — enforced by a contract test.
    produces_event_log: bool = True
    # Write-back ("close the loop"): the connector can CREATE a record — an
    # issue / ticket / incident / case — back in the source system, not just
    # read from it. Drives the action-engine ``create_external_record`` action
    # and the connector picker in the action-rule UI. A connector that sets this
    # True MUST implement ``BaseConnector.create_record`` — enforced by a
    # contract test.
    supports_write_back: bool = False
    write_back_label: str | None = Field(
        default=None,
        description="UI label for the write-back action, e.g. 'Create Jira issue'.",
    )
    variants: dict[str, str] = Field(
        default_factory=dict,
        description="For multi-type connectors: {connector_type_id: label}. "
        "Empty means the connector serves only `id`.",
    )

    @model_validator(mode="after")
    def _check_variants(self) -> "ConnectorMeta":
        if self.variants and self.id not in self.variants:
            raise ValueError(
                f"ConnectorMeta(id={self.id!r}) must appear in its own variants map"
            )
        return self

    @property
    def ids(self) -> tuple[str, ...]:
        """Every ConnectorType value this connector services."""
        return tuple(self.variants) if self.variants else (self.id,)


# id -> connector class. Populated by ``__init_subclass__`` as modules import.
_REGISTRY: dict[str, type["BaseConnector"]] = {}


class BaseConnector(ABC):
    """Abstract base connector for data source integrations.

    Subclasses that set a ``meta = ConnectorMeta(...)`` class attribute are
    registered automatically under every id in ``meta.ids``. Subclasses without
    ``meta`` (e.g. the orphaned XES connector, ingested via the upload path
    rather than dispatched) are intentionally left unregistered.
    """

    meta: ClassVar[ConnectorMeta | None] = None

    # Config keys that hold a full http(s) URL, and keys that hold a bare host
    # name or address, the connector connects to. ``validate_config`` runs
    # every one through the connector network policy (``net_policy``).
    url_fields: ClassVar[tuple[str, ...]] = ()
    host_fields: ClassVar[tuple[str, ...]] = ()

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        meta = cls.__dict__.get("meta")
        if meta is None:
            return  # not a dispatchable connector
        if not isinstance(meta, ConnectorMeta):
            raise TypeError(
                f"{cls.__name__}.meta must be a ConnectorMeta, got {type(meta)!r}"
            )
        for cid in meta.ids:
            existing = _REGISTRY.get(cid)
            if existing is not None and existing is not cls:
                raise RuntimeError(
                    f"Connector id {cid!r} already registered by "
                    f"{existing.__name__}; {cls.__name__} cannot reuse it."
                )
            _REGISTRY[cid] = cls
        logger.debug("registered connector %s under %s", cls.__name__, meta.ids)

    def validate_config(
        self, config: dict, *, project_id=None, at_create: bool = False
    ) -> dict:
        """Check where ``config`` points before it is saved or used.

        The API calls this when a connector is created or updated
        (``at_create=True``) and again before every test, schema read and
        sync, so a row saved before a check existed is still refused. Returns
        the config to hand to the connector methods (a copy; a subclass may
        normalise it, for example to a resolved file path). Raises
        ``ValueError`` (``UnsafeUrlError`` is one) with a message safe to show
        the user. Blocking: it resolves DNS, so async callers run it in a
        thread.
        """
        from app.services.connectors.net_policy import check_host, check_url

        config = dict(config or {})
        for key in self.url_fields:
            value = config.get(key)
            if value in (None, ""):
                continue
            if not isinstance(value, str):
                raise ValueError(f"'{key}' must be a URL")
            check_url(value.strip(), at_create=at_create)
        for key in self.host_fields:
            value = config.get(key)
            if value in (None, ""):
                continue
            if not isinstance(value, str):
                raise ValueError(f"'{key}' must be a host name or address")
            check_host(value, at_create=at_create)
        return config

    @abstractmethod
    async def test_connection(self, config: dict) -> dict:
        """
        Test if the connection works with the given configuration.

        Returns: {"success": bool, "message": str}
        """
        pass

    @abstractmethod
    async def fetch_data(
        self, config: dict, column_mapping: dict, since: datetime | None = None
    ) -> str:
        """
        Fetch data from the source and save it to a local file.

        Connectors that declare ``meta.supports_incremental`` are called with
        ``since`` (a datetime high-watermark, possibly rewound by an overlap
        window) and should fetch only rows changed at/after it. Connectors that
        do not are called without it, so they need not accept the parameter.

        Returns: file_path — path to the saved file on disk.
        """
        pass

    def get_default_column_mapping(self, config: dict) -> dict | None:
        """
        Return a pre-filled column mapping for connectors with known schemas.
        Returns None if the user must specify mapping manually.
        """
        return None

    @abstractmethod
    async def get_schema(self, config: dict) -> dict:
        """
        Get the available schema (tables/columns) from the data source.

        Returns: {"tables": [{"name": str, "columns": [{"name": str, "type": str}, ...]}, ...]}
        """
        pass

    # ── Discovery, preview and setup checks ─────────────────────────────────
    #
    # Defaults that work for every connector through get_schema and
    # fetch_data. The database connector overrides them with cheaper,
    # read-only versions (row estimates, LIMIT queries, a TCP probe).

    # The config key that picks the table or object to read (Salesforce
    # object_type, ServiceNow table ...). Preview sets it to the picked name.
    object_field: ClassVar[str | None] = None
    # Config keys that cap how many records a fetch reads. A preview sets them
    # to the preview size so it doesn't pull the whole source.
    limit_fields: ClassVar[tuple[str, ...]] = (
        "limit", "max_results", "max_items", "max_tickets", "max_orders", "max_records",
    )

    async def probe_reach(self, config: dict) -> str | None:
        """Check that the server answers before signing in. Return a short
        message ("Reached in 42 ms") or None when the connector has no
        separate reach check (sign-in then covers it). Raise ConnectionError
        with a safe message when the server can't be reached."""
        return None

    async def discover(self, config: dict) -> list[dict]:
        """Tables or objects the credentials can read:
        ``[{name, columns: [{name, type}], row_count, looks_like_event_log}]``.
        ``row_count`` is an estimate, or None where counting isn't cheap."""
        from app.services.connectors.column_roles import looks_like_event_log

        schema = await self.get_schema(config)
        out: list[dict] = []
        for t in (schema or {}).get("tables", []) or []:
            if not isinstance(t, dict) or not t.get("name"):
                continue
            cols = [
                c if isinstance(c, dict) else {"name": str(c), "type": ""}
                for c in t.get("columns", []) or []
            ]
            out.append({
                "name": str(t["name"]),
                "columns": cols,
                "row_count": t.get("row_count"),
                "looks_like_event_log": looks_like_event_log(cols),
            })
        for key in ("endpoints", "resources", "views"):
            for item in (schema or {}).get(key, []) or []:
                name = item.get("name") if isinstance(item, dict) else item
                if name:
                    out.append({"name": str(name), "columns": [], "row_count": None,
                                "looks_like_event_log": False})
        return out

    async def preview(
        self, config: dict, *, table: str | None = None, query: str | None = None, limit: int = 20
    ):
        """Up to ``limit`` rows as a DataFrame, read without saving anything.

        The default runs a capped fetch into a temporary file, reads its first
        rows and deletes it.
        """
        import os

        from app.services.log_builder import _load_dataframe

        cfg = dict(config)
        if table and self.object_field:
            cfg[self.object_field] = table
        if query:
            cfg["query"] = query
        for key in self.limit_fields:
            cfg[key] = limit
        path = await self.fetch_data(config=cfg, column_mapping={})
        try:
            df = _load_dataframe(path)
        finally:
            try:
                os.remove(path)
            except OSError:
                pass
        return df.head(limit)

    # ── Reading several tables (process discovery) ──────────────────────────
    #
    # What the discovery agent and a saved log plan read through. Table and
    # column names always come from the source's own list, never from free
    # text, and every call only reads.

    supports_discovery: ClassVar[bool] = False
    # True where the connector makes the events itself, so ``ready_plan`` can
    # say what the log is and no search is needed.
    known_plan: ClassVar[bool] = False

    async def list_objects(self, config: dict) -> list[dict]:
        """Every table: ``{name, label, columns, row_count, foreign_keys}``.
        ``columns`` is None where listing them needs ``describe_object``."""
        return await self.discover(config)

    async def describe_object(self, config: dict, table: str) -> list[dict]:
        """The columns of one table: ``{name, type}``, with ``label`` and
        ``ref_table`` where the source says so."""
        raise NotImplementedError

    async def lookup(self, config: dict, table: str, columns: list[dict], *, column: str | None = None,
                     values: list | None = None, contains: bool = False, limit: int = 1000):
        """Up to ``limit`` rows as a DataFrame. With ``column``, only the rows
        where it is one of ``values`` (or contains one of them as text)."""
        raise NotImplementedError

    async def read_table(self, config: dict, table: str, columns: list[str]) -> str:
        """All rows of these columns, as the path of a Parquet file."""
        raise NotImplementedError

    async def create_record(self, config: dict, payload: dict) -> dict:
        """Write-back: create a record (issue / ticket / incident / case) in the
        source system. Only connectors that declare
        ``meta.supports_write_back = True`` override this.

        ``payload`` keys (all supplied by the action engine):
          * ``title``       — short summary / subject / title (already templated)
          * ``description`` — longer body (already templated)
          * ``priority``    — generic level ``low|medium|high|urgent`` or ``None``
          * ``case_id``     — the process-mining case that triggered the action
          * ``case``        — the full case snapshot dict
          * ``fields``      — connector-specific overrides (issue_type, labels, …)
          * ``rule_id``     — id of the firing action rule (may be ``None``)

        Returns ``{"external_id": str, "url": str, "raw": dict}`` on success.
        Raises on failure — the action engine catches it and records the error.
        """
        raise NotImplementedError(
            f"{type(self).__name__} does not support write-back (create_record)"
        )
