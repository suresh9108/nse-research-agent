from datetime import date

import httpx
import pytest

from nse_research_agent.config import load_settings
from nse_research_agent.history import HistoryError, LiveCandleClient
from nse_research_agent.rate_limit import RateLimitScheduler


class ImmediateLimiter(RateLimitScheduler):
    def wait_turn(self) -> None:
        return None

    def backoff(self, attempt: int) -> None:
        return None


def test_live_client_parses_success(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = load_settings()
    client = LiveCandleClient(settings, "secret-token", ImmediateLimiter())

    def fake_get(url, headers):
        assert "secret-token" in headers["Authorization"]
        request = httpx.Request("GET", url)
        return httpx.Response(
            200,
            json={
                "status": "success",
                "data": {
                    "candles": [
                        ["2026-12-15T00:00:00+05:30", 10, 11, 9, 10.5, 1000, 0]
                    ]
                },
            },
            request=request,
        )

    monkeypatch.setattr(client._client, "get", fake_get)
    rows = client.fetch_daily("NSE_EQ|INE002A01018", date(2026, 12, 15), date(2026, 12, 15))
    assert rows[0][4] == 10.5
    client.close()


def test_live_client_auth_error_hides_token() -> None:
    settings = load_settings()
    client = LiveCandleClient(settings, "secret-token", ImmediateLimiter())

    def fake_get(url, headers):
        request = httpx.Request("GET", url)
        return httpx.Response(401, json={"status": "error"}, request=request)

    client._client.get = fake_get  # type: ignore[method-assign]
    with pytest.raises(HistoryError) as exc:
        client.fetch_daily("NSE_EQ|INE002A01018", date(2026, 12, 15), date(2026, 12, 15))
    assert "secret-token" not in str(exc.value)
    client.close()
