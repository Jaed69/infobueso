"""Local cache, usage ledger and API keys."""

import json
import os
import sqlite3
import time
from pathlib import Path

DAY = 86400


def data_dir() -> Path:
    base = os.environ.get("BUSCADOR_HOME") or os.path.expanduser("~/.local/share/buscador")
    path = Path(base)
    path.mkdir(parents=True, exist_ok=True)
    return path


NAMES = ("keenable", "parallel", "exa", "octen", "openalex")


def keys_path() -> Path:
    if path := os.environ.get("BUSCADOR_KEYS"):
        return Path(path)
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return Path(base) / "buscador" / "keys.json"


def _read(path: Path) -> dict:
    try:
        found = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def load_keys() -> dict[str, str]:
    """Environment variables win, then `buscar --setup`, then Gentle Shell's file. Values are never logged."""
    own = _read(keys_path())
    # Gentle Shell's format, also accepted in the file named by BUSCADOR_KEYS
    config = own if os.environ.get("BUSCADOR_KEYS") else _read(
        Path(os.path.expanduser("~/.gentle-shell/agent/web-search.json")))
    shared = {name: config.get(f"{name}ApiKey") for name in NAMES}
    shared["octen"] = ((config.get("customSearchProviders") or {}).get("octen") or {}).get("apiKey")
    keys = {}
    for name in NAMES:
        value = os.environ.get(f"{name.upper()}_API_KEY") or own.get(name) or shared.get(name)
        if isinstance(value, str) and value and value[0] not in "$!":
            keys[name] = value
    return keys


def save_keys(new: dict[str, str]) -> Path:
    path = keys_path()
    if path.exists() and not _read(path) and path.read_text(encoding="utf-8").strip() not in ("", "{}"):
        raise SystemExit(f"buscar: {path} is damaged; fix or move it first. Nothing was saved.")
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.unlink(missing_ok=True)
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        json.dump(_read(path) | new, handle, indent=2)
    os.replace(temporary, path)
    return path


class Store:
    def __init__(self, path: Path | None = None):
        self.db = sqlite3.connect(path or data_dir() / "buscador.db", timeout=10)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("CREATE TABLE IF NOT EXISTS cache (key TEXT PRIMARY KEY, at REAL, value TEXT)")
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS usage (at REAL, engine TEXT, ok INTEGER, seconds REAL, usd REAL)"
        )
        self.db.commit()

    def get(self, key: str, max_age: float):
        row = self.db.execute("SELECT at, value FROM cache WHERE key = ?", (key,)).fetchone()
        if row and time.time() - row[0] <= max_age:
            return json.loads(row[1])
        return None

    def put(self, key: str, value) -> None:
        with self.db:
            self.db.execute("DELETE FROM cache WHERE at < ?", (time.time() - 30 * DAY,))
            self.db.execute(
                "INSERT OR REPLACE INTO cache VALUES (?, ?, ?)",
                (key, time.time(), json.dumps(value, ensure_ascii=False)),
            )

    def log(self, engine: str, ok: bool, seconds: float, usd: float) -> None:
        with self.db:
            self.db.execute(
                "INSERT INTO usage VALUES (?, ?, ?, ?, ?)", (time.time(), engine, int(ok), seconds, usd)
            )

    def count_since(self, engine: str, seconds: float) -> int:
        return self.db.execute(
            "SELECT COUNT(*) FROM usage WHERE engine = ? AND at > ?", (engine, time.time() - seconds)
        ).fetchone()[0]

    def month_usd(self, engine: str) -> float:
        start = time.mktime(time.strptime(time.strftime("%Y-%m-01"), "%Y-%m-%d"))
        return self.db.execute(
            "SELECT COALESCE(SUM(usd), 0) FROM usage WHERE engine = ? AND at >= ?", (engine, start)
        ).fetchone()[0]

    def total_usd(self, engine: str) -> float:
        return self.db.execute("SELECT COALESCE(SUM(usd), 0) FROM usage WHERE engine = ?", (engine,)).fetchone()[0]

    def month_summary(self) -> list[tuple]:
        start = time.mktime(time.strptime(time.strftime("%Y-%m-01"), "%Y-%m-%d"))
        return self.db.execute(
            "SELECT engine, COUNT(*), SUM(ok), AVG(seconds), SUM(usd) FROM usage"
            " WHERE at >= ? GROUP BY engine ORDER BY 2 DESC",
            (start,),
        ).fetchall()
