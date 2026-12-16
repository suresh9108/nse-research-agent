from __future__ import annotations

from pathlib import Path


ORDER_PHRASES = (
    "Place order",
    "PLACE ORDER",
    "Buy now",
    "Sell now",
    "/orders",
    "placeOrder(",
)


def _android_sources(repo_root: Path) -> list[Path]:
    root = repo_root / "android"
    return [
        path
        for path in root.rglob("*")
        if path.is_file() and path.suffix in {".kt", ".xml", ".kts"}
    ]


def test_android_project_exists(repo_root: Path) -> None:
    assert (repo_root / "android" / "app" / "src" / "main" / "AndroidManifest.xml").is_file()
    screens = repo_root / "android" / "app" / "src" / "main" / "java" / "nse" / "research" / "agent" / "ui"
    for name in (
        "HomeScreen.kt",
        "SignalsScreen.kt",
        "DetailScreen.kt",
        "HistoryScreen.kt",
        "PaperScreen.kt",
        "ReportScreen.kt",
        "SettingsScreen.kt",
        "PairingScreen.kt",
    ):
        assert (screens / name).is_file(), name


def test_android_sources_have_no_order_controls(repo_root: Path) -> None:
    sources = _android_sources(repo_root)
    assert sources
    joined = "\n".join(path.read_text(encoding="utf-8") for path in sources)
    for phrase in ORDER_PHRASES:
        assert phrase not in joined, phrase
    assert "never places orders" in joined
    assert "will not place an order" in joined
    assert "Order placement" in joined
    manifest = (repo_root / "android" / "app" / "src" / "main" / "AndroidManifest.xml").read_text(
        encoding="utf-8"
    )
    assert "INTERNET" in manifest
    assert "order" not in manifest.lower()


def test_android_tree_has_no_secrets(repo_root: Path) -> None:
    root = repo_root / "android"
    skip_dirs = {".gradle", "build", ".idea"}
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        if any(part in skip_dirs for part in path.parts):
            continue
        assert path.name != "google-services.json"
        if path.name == "local.properties":
            continue
        if path.suffix.lower() in {".png", ".jpg", ".jar", ".apk", ".so"}:
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        assert "UPSTOX_ACCESS_TOKEN" not in text
        assert "BEGIN PRIVATE KEY" not in text
        assert "BEGIN RSA PRIVATE KEY" not in text
