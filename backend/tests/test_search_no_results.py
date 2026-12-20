"""POST /search/no-results counts a palette search that found nothing.

Viewers can call it (it is in the write guard's self-service list) and it
stores a usage event with no query text.
"""

from unittest.mock import AsyncMock, patch

import pytest

from app.models import UserRole
from tests.conftest import auth_header


@pytest.mark.asyncio
async def test_no_results_counter_records_a_count_only(make_user, client):
    _, token = await make_user(role=UserRole.viewer)
    with patch("app.services.infra.usage.record_usage", new=AsyncMock()) as rec:
        res = await client.post("/api/v1/search/no-results", headers=auth_header(token))
    assert res.status_code == 204
    rec.assert_awaited_once()
    args = rec.await_args.args
    assert args[1:] == ("palette_no_results", 1)


@pytest.mark.asyncio
async def test_no_results_counter_needs_sign_in(client):
    res = await client.post("/api/v1/search/no-results")
    assert res.status_code == 401
