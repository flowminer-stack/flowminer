import enum
import uuid

from sqlalchemy import Column, DateTime, Enum as SQLEnum, ForeignKey, Index, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSON, UUID
from sqlalchemy.sql import func

from app.database import Base


class ConnectorType(str, enum.Enum):
    postgresql = "postgresql"
    mysql = "mysql"
    sqlserver = "sqlserver"
    csv_watch = "csv_watch"
    api_endpoint = "api_endpoint"
    jira = "jira"
    github = "github"
    odoo = "odoo"
    zendesk = "zendesk"
    # Enterprise connectors
    sap = "sap"
    salesforce = "salesforce"
    servicenow = "servicenow"
    snowflake = "snowflake"
    bigquery = "bigquery"
    oracle = "oracle"
    dynamics365 = "dynamics365"
    workday = "workday"
    oracle_fusion = "oracle_fusion"
    coupa = "coupa"
    ariba = "ariba"
    shopify = "shopify"


class ConnectorStatus(str, enum.Enum):
    active = "active"
    inactive = "inactive"
    error = "error"


class Connector(Base):
    __tablename__ = "connectors"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id = Column(
        UUID(as_uuid=True), ForeignKey("projects.id"), nullable=False
    )
    name = Column(String, nullable=False)
    connector_type = Column(SQLEnum(ConnectorType), nullable=False)
    config = Column(JSON, default={})
    column_mapping = Column(JSON, default={})
    schedule = Column(String, nullable=True)
    last_sync = Column(DateTime(timezone=True), nullable=True)
    status = Column(
        SQLEnum(ConnectorStatus), default=ConnectorStatus.inactive, nullable=False
    )
    error_message = Column(Text, nullable=True)
    # Incremental-sync state: {"cursor_field", "cursor_value", "synced_at"}.
    # Written after each successful sync; used (with an optional overlap window)
    # to compute the next `since`. See services/connectors/incremental.py.
    sync_state = Column(JSON, nullable=True)
    # The one event log this connector keeps up to date. Every sync refreshes
    # it in place, so its id (and the dashboards and links built on it) stays
    # the same. Set on the first successful sync.
    event_log_id = Column(
        UUID(as_uuid=True),
        ForeignKey("event_logs.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_by = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class SyncRunStatus(str, enum.Enum):
    queued = "queued"
    running = "running"
    succeeded = "succeeded"
    failed = "failed"


class ConnectorSyncRun(Base):
    """One manual or scheduled sync of a connector.

    The API creates the row, a worker (or the request itself when no worker
    is available) runs it, and the UI polls it for ``stage`` and
    ``rows_fetched``. Status and stage are plain strings so a new stage needs
    no database migration.
    """

    __tablename__ = "connector_sync_runs"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    connector_id = Column(
        UUID(as_uuid=True),
        ForeignKey("connectors.id", ondelete="CASCADE"),
        nullable=False,
    )
    status = Column(String(16), nullable=False, default=SyncRunStatus.queued.value)
    # connecting | fetching | building_log | computing_stats | done
    stage = Column(String(32), nullable=True)
    rows_fetched = Column(Integer, nullable=False, default=0)
    # manual | scheduled
    trigger = Column(String(16), nullable=False, default="manual")
    message = Column(Text, nullable=True)
    error = Column(Text, nullable=True)
    event_log_id = Column(
        UUID(as_uuid=True),
        ForeignKey("event_logs.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    started_at = Column(DateTime(timezone=True), nullable=True)
    finished_at = Column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index("ix_connector_sync_runs_connector_created", "connector_id", "created_at"),
    )
