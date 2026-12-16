from __future__ import annotations

import os
from pathlib import Path

import pytest

from nse_research_agent.cli import main
from nse_research_agent.token import TokenError, load_live_token, token_configured


def test_live_token_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("UPSTOX_ACCESS_TOKEN", raising=False)
    monkeypatch.delenv("UPSTOX_TOKEN_FILE", raising=False)
    assert token_configured() is False
    with pytest.raises(TokenError) as exc:
        load_live_token()
    message = str(exc.value)
    assert "UPSTOX_ACCESS_TOKEN" in message
    assert "UPSTOX_TOKEN_FILE" in message


def test_token_file_outside_repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    token_path = tmp_path / "upstox-token.txt"
    token_path.write_text("fixture-token-value\n", encoding="utf-8")
    monkeypatch.delenv("UPSTOX_ACCESS_TOKEN", raising=False)
    monkeypatch.setenv("UPSTOX_TOKEN_FILE", str(token_path))
    assert load_live_token() == "fixture-token-value"


def test_token_file_inside_repo_is_rejected(repo_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    inside = repo_root / "should-not-exist-token.txt"
    monkeypatch.delenv("UPSTOX_ACCESS_TOKEN", raising=False)
    monkeypatch.setenv("UPSTOX_TOKEN_FILE", str(inside))
    with pytest.raises(TokenError) as exc:
        load_live_token()
    assert "outside this repository" in str(exc.value)
    assert "fixture-token-value" not in str(exc.value)


def test_live_cli_fails_without_token(data_dir: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code = main(["ingest-instruments", "--live"])
    captured = capsys.readouterr()
    assert code == 2
    assert "UPSTOX_ACCESS_TOKEN" in captured.err
    assert "UPSTOX_TOKEN_FILE" in captured.err
    history_code = main(["download-history", "--live"])
    history_captured = capsys.readouterr()
    assert history_code == 2
    assert "UPSTOX_ACCESS_TOKEN" in history_captured.err
    monitor_code = main(["monitor", "--live"])
    monitor_captured = capsys.readouterr()
    assert monitor_code == 2
    assert "UPSTOX_ACCESS_TOKEN" in monitor_captured.err
    pipeline_code = main(["run-pipeline"])
    pipeline_captured = capsys.readouterr()
    assert pipeline_code == 1
    assert "snapshot" in pipeline_captured.err.lower()


def test_live_cli_never_prints_token(
    data_dir: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    secret = "super-secret-analytics-token-value"
    monkeypatch.setenv("UPSTOX_ACCESS_TOKEN", secret)

    def boom(*_args, **_kwargs):
        raise RuntimeError(f"upstream said {secret}")

    monkeypatch.setattr("nse_research_agent.cli.ingest_instruments", boom)
    code = main(["ingest-instruments", "--live"])
    captured = capsys.readouterr()
    assert code == 1
    combined = captured.out + captured.err
    assert secret not in combined
    assert "UPSTOX_ACCESS_TOKEN" not in combined or secret not in combined


def test_offline_bootstrap_needs_no_token(data_dir: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code = main(["offline-bootstrap"])
    captured = capsys.readouterr()
    assert code == 0
    assert '"kept_count": 48' in captured.out
    assert '"symbols": 48' in captured.out
    assert '"screen_passers": 41' in captured.out
    assert '"broken_dropped": 2' in captured.out
    status = main(["status"])
    status_out = capsys.readouterr().out
    assert status == 0
    assert '"token_configured": false' in status_out
    assert '"screen_passers": 41' in status_out
