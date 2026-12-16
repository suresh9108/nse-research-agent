"""Phone pairing for the private host API.

The host prints a one-time pairing code. The phone exchanges it for a device
secret. Secrets are stored hashed. Values are never written to logs or status.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import timedelta
from pathlib import Path
from typing import Any

from nse_research_agent.clock import now_ist, to_ist_iso
from nse_research_agent.config import Settings
from nse_research_agent.store import Store


PAIRING_CODE_TTL_MINUTES = 15
PAIRING_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
PAIRING_CODE_LENGTH = 8


class PairingError(RuntimeError):
    pass


def pairing_salt(data_dir: Path) -> bytes:
    data_dir.mkdir(parents=True, exist_ok=True)
    path = data_dir / "pairing.salt"
    if not path.is_file():
        path.write_bytes(secrets.token_bytes(32))
    return path.read_bytes()


def hash_secret(value: str, salt: bytes) -> str:
    return hmac.new(salt, value.encode("utf-8"), hashlib.sha256).hexdigest()


def _new_pairing_code() -> str:
    return "".join(secrets.choice(PAIRING_ALPHABET) for _ in range(PAIRING_CODE_LENGTH))


def start_pairing(store: Store, settings: Settings) -> dict[str, Any]:
    salt = pairing_salt(settings.data_dir)
    code = _new_pairing_code()
    created = now_ist()
    expires = created + timedelta(minutes=PAIRING_CODE_TTL_MINUTES)
    store.insert_pairing_challenge(
        {
            "code_hash": hash_secret(code, salt),
            "expires_at": to_ist_iso(expires),
            "used": False,
            "created_at": to_ist_iso(created),
        }
    )
    return {
        "pairing_code": code,
        "expires_at": to_ist_iso(expires),
        "ttl_minutes": PAIRING_CODE_TTL_MINUTES,
        "orders": "disabled",
        "note": "Enter this code on the phone. The code is shown once and is not stored in plaintext.",
    }


def complete_pairing(
    store: Store,
    settings: Settings,
    *,
    code: str,
    device_name: str,
    fcm_token: str | None = None,
) -> dict[str, Any]:
    offered = (code or "").strip().upper()
    name = (device_name or "").strip() or "phone"
    if not offered:
        raise PairingError("Pairing code is required.")
    salt = pairing_salt(settings.data_dir)
    offered_hash = hash_secret(offered, salt)
    now = now_ist()
    match = None
    for challenge in store.unused_pairing_challenges():
        if not hmac.compare_digest(str(challenge["code_hash"]), offered_hash):
            continue
        expires = challenge["expires_at"]
        if expires < to_ist_iso(now):
            continue
        match = challenge
        break
    if match is None:
        raise PairingError("Pairing code is invalid or expired.")
    store.mark_pairing_challenge_used(int(match["challenge_id"]))
    device_id = secrets.token_hex(8)
    device_secret = secrets.token_urlsafe(32)
    created = to_ist_iso(now)
    store.insert_paired_device(
        {
            "device_id": device_id,
            "device_name": name,
            "secret_hash": hash_secret(device_secret, salt),
            "fcm_token": (fcm_token or "").strip() or None,
            "created_at": created,
            "last_seen_at": created,
            "revoked": False,
        }
    )
    return {
        "device_id": device_id,
        "device_secret": device_secret,
        "device_name": name,
        "paired": True,
        "orders": "disabled",
        "note": "Store the device secret on the phone. It is returned once and never printed by status.",
    }


def authenticate_device(store: Store, settings: Settings, secret: str | None) -> dict[str, Any] | None:
    offered = (secret or "").strip()
    if not offered:
        return None
    salt = pairing_salt(settings.data_dir)
    device = store.device_by_secret_hash(hash_secret(offered, salt))
    if device is None:
        return None
    store.touch_device(device["device_id"], to_ist_iso(now_ist()))
    return device


def pairing_state(store: Store) -> dict[str, Any]:
    devices = store.paired_devices()
    open_challenges = [
        row
        for row in store.unused_pairing_challenges()
        if row["expires_at"] >= to_ist_iso(now_ist())
    ]
    return {
        "paired": bool(devices),
        "device_count": len(devices),
        "devices": [
            {
                "device_id": row["device_id"],
                "device_name": row["device_name"],
                "created_at": row["created_at"],
                "last_seen_at": row["last_seen_at"],
                "fcm_token_configured": bool(row.get("fcm_token")),
            }
            for row in devices
        ],
        "pairing_open": bool(open_challenges),
        "orders": "disabled",
    }


def extract_bearer(authorization: str | None, header_secret: str | None = None) -> str | None:
    if header_secret and header_secret.strip():
        return header_secret.strip()
    text = (authorization or "").strip()
    if text.lower().startswith("bearer "):
        return text[7:].strip() or None
    return None
