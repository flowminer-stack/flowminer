"""Fixtures for the audit tests in this folder.

Inherits ``client``, ``db_session``, ``make_user`` and ``test_engine`` from
``tests/conftest.py``. The analytics track adds ``audit``: one analyst user,
one project, and a helper that turns a DataFrame into a ready event log.
"""

from __future__ import annotations

import pytest_asyncio

from tests.audit.analytics_support import AuditApi


@pytest_asyncio.fixture
async def audit(client, db_session, make_user, tmp_path) -> AuditApi:
    user, token = await make_user()
    api = AuditApi(client=client, token=token, db_session=db_session, tmp_path=tmp_path, user=user)
    await api.init_project()
    return api
