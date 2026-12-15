"""`make doctor` catches a restore next to the wrong encryption key (S-010)."""

from __future__ import annotations

import json
import uuid

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from typer.testing import CliRunner

import app.models  # noqa: F401
from app import cli
from app.database import Base
from app.models import Connector, ConnectorType, SystemSetting
from app.services.infra import secret_box


def _foreign_ciphertext(value) -> str:
    """What another install (another key) stored for ``value``."""
    other = Fernet(Fernet.generate_key())
    return "fne::" + other.encrypt(json.dumps(value).encode()).decode()


@pytest.fixture
def db(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'doctor.db'}")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr(cli, "SessionLocal", Session)
    yield Session
    engine.dispose()


def _connector(config: dict) -> Connector:
    return Connector(id=uuid.uuid4(), project_id=uuid.uuid4(), created_by=uuid.uuid4(),
                     name="ERP", connector_type=ConnectorType.postgresql, config=config)


def test_all_secrets_readable(db):
    with db() as s:
        s.add(SystemSetting(key="llm.api_key", value_encrypted=secret_box.encrypt_value("sk-live")))
        s.add(SystemSetting(key="llm.unset", value_encrypted=None))
        s.add(_connector({"host": "db", "password": secret_box.encrypt_value("hunter2")}))
        s.commit()
        assert cli.stored_secret_check(s) == (2, [])


def test_secrets_from_another_key_are_reported_by_name(db):
    with db() as s:
        s.add(SystemSetting(key="llm.api_key", value_encrypted=_foreign_ciphertext("sk-live")))
        s.add(SystemSetting(key="llm.provider", value_encrypted=secret_box.encrypt_value("openrouter")))
        s.add(_connector({"host": "db", "password": _foreign_ciphertext("hunter2")}))
        s.commit()
        total, unreadable = cli.stored_secret_check(s)
    assert total == 3
    assert unreadable == ["setting llm.api_key", "connector 'ERP' password"]


def test_doctor_fails_and_says_what_to_do(db):
    with db() as s:
        s.add(SystemSetting(key="llm.api_key", value_encrypted=_foreign_ciphertext("sk-live")))
        s.commit()

    result = CliRunner().invoke(cli.app, ["doctor"])

    line = next(l for l in result.output.splitlines() if "stored secrets" in l)
    assert line.startswith("[FAIL]")
    assert "1 of 1 can't be decrypted" in line
    assert "different FLOWMINER_ENCRYPTION_KEY" in line
    assert result.exit_code == 1


def test_key_fingerprint_is_stable_and_not_the_key():
    fp = cli.key_fingerprint()
    assert fp and len(fp) == 16
    assert fp == cli.key_fingerprint()
    assert fp not in secret_box._KEY.decode()
    result = CliRunner().invoke(cli.app, ["key-fingerprint"])
    assert result.exit_code == 0 and result.output.strip() == fp
