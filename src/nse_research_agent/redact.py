from __future__ import annotations


def redact_text(text: str, secrets: list[str] | None = None) -> str:
    """Remove secret values from messages. Never used to print a token."""
    cleaned = text or ""
    for secret in secrets or []:
        if secret:
            cleaned = cleaned.replace(secret, "[redacted]")
    return cleaned


def contains_secret(text: str, secrets: list[str] | None = None) -> bool:
    for secret in secrets or []:
        if secret and secret in (text or ""):
            return True
    return False
