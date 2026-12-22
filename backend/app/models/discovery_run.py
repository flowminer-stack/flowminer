import uuid

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Index, String, Text
from sqlalchemy.dialects.postgresql import JSON, UUID
from sqlalchemy.sql import func

from app.database import Base


class DiscoveryRun(Base):
    """One search for a process in a source, by the discovery agent.

    The source is a connector or uploaded files. ``steps`` is what the agent
    did, for the page to show; ``proposal`` and ``report`` are what it
    suggests and how that looks on a few real cases.
    """

    __tablename__ = "discovery_runs"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id = Column(UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False)
    connector_id = Column(UUID(as_uuid=True), ForeignKey("connectors.id", ondelete="CASCADE"), nullable=True)
    created_by = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    # queued | running | ready | failed | cancelled
    status = Column(String(16), nullable=False, default="queued")
    # Uploaded files, [{path, name}], when there is no connector.
    files = Column(JSON, nullable=True)
    goal = Column(Text, nullable=True)
    # The change the user asked for last.
    request = Column(Text, nullable=True)
    share_values = Column(Boolean, nullable=False, default=True)
    steps = Column(JSON, nullable=False, default=list)
    proposal = Column(JSON, nullable=True)
    report = Column(JSON, nullable=True)
    error = Column(Text, nullable=True)
    event_log_id = Column(UUID(as_uuid=True), ForeignKey("event_logs.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    __table_args__ = (Index("ix_discovery_runs_project_created", "project_id", "created_at"),)
