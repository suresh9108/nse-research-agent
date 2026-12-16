from __future__ import annotations

import os
from pathlib import Path

from nse_research_agent.config import REPO_ROOT


class TokenError(RuntimeError):
    """Live market-data token is missing or unusable. Message never includes the token."""


LIVE_TOKEN_HELP = (
    "Live Upstox commands need a market-data token on this host. "
    "Set UPSTOX_ACCESS_TOKEN, or set UPSTOX_TOKEN_FILE to a file outside this repository. "
    "Do not put the token in the repo, in chat, or in command output."
)


def _repo_root() -> Path:
    return REPO_ROOT.resolve()


def token_file_is_inside_repo(path: Path) -> bool:
    try:
        resolved = path.expanduser().resolve()
        resolved.relative_to(_repo_root())
        return True
    except (OSError, ValueError):
        return False


def token_configured() -> bool:
    try:
        load_live_token()
        return True
    except TokenError:
        return False


def load_live_token() -> str:
    env_token = os.environ.get("UPSTOX_ACCESS_TOKEN", "").strip()
    file_value = os.environ.get("UPSTOX_TOKEN_FILE", "").strip()

    if env_token:
        return env_token

    if not file_value:
        raise TokenError(LIVE_TOKEN_HELP)

    token_path = Path(file_value).expanduser()
    if token_file_is_inside_repo(token_path):
        raise TokenError(
            "UPSTOX_TOKEN_FILE must point to a file outside this repository. "
            "Token values are never printed."
        )
    if not token_path.is_file():
        raise TokenError(
            "UPSTOX_TOKEN_FILE is set, but that file is missing or unreadable. "
            "Token values are never printed."
        )
    try:
        token = token_path.read_text(encoding="utf-8").strip()
    except OSError as exc:
        raise TokenError(
            "UPSTOX_TOKEN_FILE could not be read. Token values are never printed."
        ) from exc
    if not token:
        raise TokenError(
            "UPSTOX_TOKEN_FILE is empty. Token values are never printed."
        )
    return token


def require_live_token() -> str:
    return load_live_token()
