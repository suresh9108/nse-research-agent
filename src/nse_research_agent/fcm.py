"""FCM credentials and send. Used only when a host credential file exists.

Credential values are never printed. Files inside this repository are refused.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Callable

from nse_research_agent.config import REPO_ROOT
from nse_research_agent.token import token_file_is_inside_repo


FCM_HELP = (
    "FCM is optional. Set FCM_SERVICE_ACCOUNT_FILE to a JSON file outside this repository "
    "and FCM_PROJECT_ID. Without those credentials the host writes a local notification log."
)


class FcmError(RuntimeError):
    """FCM is missing or unusable. Message never includes credential values."""


def fcm_configured() -> bool:
    try:
        load_fcm_credentials()
        return True
    except FcmError:
        return False


def load_fcm_credentials() -> dict[str, Any]:
    file_value = os.environ.get("FCM_SERVICE_ACCOUNT_FILE", "").strip()
    project_id = os.environ.get("FCM_PROJECT_ID", "").strip()
    if not file_value:
        raise FcmError(FCM_HELP)
    path = Path(file_value).expanduser()
    if token_file_is_inside_repo(path) or _inside_repo(path):
        raise FcmError(
            "FCM_SERVICE_ACCOUNT_FILE must point to a file outside this repository. "
            "Credential values are never printed."
        )
    if not path.is_file():
        raise FcmError(
            "FCM_SERVICE_ACCOUNT_FILE is set, but that file is missing or unreadable. "
            "Credential values are never printed."
        )
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise FcmError(
            "FCM_SERVICE_ACCOUNT_FILE could not be read. Credential values are never printed."
        ) from exc
    if not isinstance(payload, dict) or not payload.get("private_key"):
        raise FcmError(
            "FCM_SERVICE_ACCOUNT_FILE is not a service-account JSON object. "
            "Credential values are never printed."
        )
    resolved_project = project_id or str(payload.get("project_id") or "").strip()
    if not resolved_project:
        raise FcmError(
            "FCM_PROJECT_ID is missing. Credential values are never printed."
        )
    return {"project_id": resolved_project, "service_account": payload, "path": str(path)}


def _inside_repo(path: Path) -> bool:
    try:
        path.expanduser().resolve().relative_to(REPO_ROOT.resolve())
        return True
    except (OSError, ValueError):
        return False


def send_fcm_message(
    *,
    device_token: str,
    title: str,
    body: str,
    data: dict[str, Any],
    credentials: dict[str, Any] | None = None,
    transport: Callable[..., dict[str, Any]] | None = None,
) -> dict[str, Any]:
    creds = credentials or load_fcm_credentials()
    message = {
        "message": {
            "token": device_token,
            "notification": {"title": title, "body": body},
            "data": {str(key): str(value) for key, value in data.items() if value is not None},
            "android": {"priority": "high"},
        }
    }
    if transport is not None:
        return transport(creds, message)
    return _http_send(creds, message)


def _http_send(credentials: dict[str, Any], message: dict[str, Any]) -> dict[str, Any]:
    try:
        from google.auth.transport.requests import Request
        from google.oauth2 import service_account
        import httpx
    except ImportError as exc:
        raise FcmError(
            "FCM credentials are present, but google-auth is not installed. "
            "The host will keep the local notification log. Credential values are never printed."
        ) from exc
    scoped = service_account.Credentials.from_service_account_info(
        credentials["service_account"],
        scopes=["https://www.googleapis.com/auth/firebase.messaging"],
    )
    scoped.refresh(Request())
    url = (
        "https://fcm.googleapis.com/v1/projects/"
        f"{credentials['project_id']}/messages:send"
    )
    response = httpx.post(
        url,
        headers={
            "Authorization": f"Bearer {scoped.token}",
            "Content-Type": "application/json; charset=utf-8",
        },
        json=message,
        timeout=20.0,
    )
    if response.status_code >= 400:
        raise FcmError("FCM send failed. Credential values are never printed.")
    return {"ok": True, "status_code": response.status_code}
