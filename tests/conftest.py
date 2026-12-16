from __future__ import annotations

import os
from pathlib import Path

import pytest

from nse_research_agent.config import load_settings
from nse_research_agent.store import Store


@pytest.fixture()
def data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("NSE_AGENT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("NSE_AGENT_DB", str(tmp_path / "data" / "nse_research.db"))
    monkeypatch.delenv("UPSTOX_ACCESS_TOKEN", raising=False)
    monkeypatch.delenv("UPSTOX_TOKEN_FILE", raising=False)
    monkeypatch.delenv("FCM_SERVICE_ACCOUNT_FILE", raising=False)
    monkeypatch.delenv("FCM_PROJECT_ID", raising=False)
    return tmp_path / "data"


@pytest.fixture()
def store(data_dir: Path) -> Store:
    settings = load_settings()
    return Store(settings.db_path)


@pytest.fixture()
def repo_root() -> Path:
    return Path(__file__).resolve().parents[1]
