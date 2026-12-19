from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class DashboardCreate(BaseModel):
    project_id: UUID | None = Field(
        default=None,
        description="Associated project ID. Null creates a cross-project dashboard.",
    )
    name: str = Field(..., min_length=1, description="Dashboard name")
    description: str | None = Field(default=None, description="Dashboard description")


class DashboardUpdate(BaseModel):
    name: str | None = Field(default=None, description="Updated dashboard name")
    description: str | None = Field(
        default=None, description="Updated dashboard description"
    )
    layout: dict | None = Field(
        default=None, description="Updated layout configuration"
    )
    widgets: list[dict] | None = Field(
        default=None, description="Updated widget list"
    )
    is_shared: bool | None = Field(
        default=None, description="Whether dashboard is shared"
    )
    share_expiry: Literal["7d", "30d", "never"] | None = Field(
        default=None,
        description=(
            "How long the public link works, counted from now: 7d, 30d or never. "
            "Used when turning sharing on (30d when left out) or to change the expiry "
            "of a link that is on."
        ),
    )


class DashboardResponse(BaseModel):
    id: UUID
    project_id: UUID | None = None
    name: str
    description: str | None = None
    layout: dict = {}
    widgets: list[dict] = []
    is_shared: bool = False
    share_token: str | None = None
    share_expires_at: datetime | None = None
    created_by: UUID
    created_at: datetime
    updated_at: datetime | None = None

    model_config = ConfigDict(from_attributes=True)


class WidgetConfig(BaseModel):
    id: str = Field(..., description="Unique widget identifier")
    type: str = Field(
        ...,
        description="Widget type (e.g., process_map, variant_chart, kpi_card, bottleneck_heatmap)",
    )
    title: str = Field(..., description="Widget display title")
    config: dict = Field(default={}, description="Widget-specific configuration")
    position: dict = Field(
        ...,
        description="Widget position with x, y, w, h properties",
    )


class DashboardFromTemplate(BaseModel):
    template_id: str = Field(..., description="Template id from GET /dashboards/templates")
    name: str | None = Field(default=None, description="Dashboard name, defaults to '<template name>: <log name>'")
    project_id: UUID | None = Field(
        default=None, description="Project ID, or null for a cross-project dashboard"
    )
    event_log_id: UUID = Field(..., description="Event log every data widget reads")
