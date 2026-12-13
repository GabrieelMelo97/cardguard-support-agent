"""Shared pytest fixtures with isolated SQLite databases per test."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from cardguard.agent.graph import CardGuardAgentService
from cardguard.api.main import create_app
from cardguard.config import Settings


@pytest.fixture()
def isolated_settings(tmp_path: Path) -> Settings:
    return Settings(
        app_env="local",
        llm_provider="deterministic",
        database_path=str(tmp_path / "test_ledger.db"),
        checkpoint_db_path=str(tmp_path / "test_checkpoints.db"),
        agent_max_steps=6,
        agent_max_tool_calls=5,
        agent_max_cost_usd=0.05,
    )


@pytest.fixture()
def agent_service(isolated_settings: Settings):
    svc = CardGuardAgentService(settings=isolated_settings)
    yield svc
    svc.close()


@pytest.fixture()
def api_client(isolated_settings: Settings):
    app = create_app(settings=isolated_settings)
    with TestClient(app) as client:
        yield client
