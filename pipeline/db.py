"""SQLite database connection, initialization, and helper utilities."""

from __future__ import annotations

import os
import re
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover - optional before deps are installed
    load_dotenv = None

ROOT_DIR = Path(__file__).resolve().parent.parent
SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"
DEFAULT_DB_PATH = ROOT_DIR / "data" / "automations.db"

if load_dotenv is not None:
    load_dotenv(ROOT_DIR / ".env")


def get_db_path(db_path: Path | str | None = None) -> Path:
    """Resolve the SQLite database path, honoring explicit overrides or DB_PATH."""
    if db_path is not None:
        resolved = Path(db_path)
    else:
        env_path = os.getenv("DB_PATH")
        resolved = Path(env_path) if env_path else DEFAULT_DB_PATH

    if not resolved.is_absolute():
        resolved = ROOT_DIR / resolved
    return resolved


def get_connection(db_path: Path | str | None = None) -> sqlite3.Connection:
    """Open a SQLite connection configured with Row factory and foreign keys."""
    path = get_db_path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    return conn


def init_db(db_path: Path | str | None = None) -> Path:
    """Create the SQLite database and apply pipeline/schema.sql idempotently."""
    path = get_db_path(db_path)
    schema_sql = SCHEMA_PATH.read_text(encoding="utf-8")
    conn = get_connection(path)
    try:
        conn.executescript(schema_sql)
        conn.commit()
    finally:
        conn.close()
    return path


@contextmanager
def db_session(db_path: Path | str | None = None) -> Iterator[sqlite3.Connection]:
    """Context manager yielding a transactional SQLite connection."""
    conn = get_connection(db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def slugify(value: str) -> str:
    """Convert arbitrary text into a lowercase URL-safe slug."""
    text = value.strip().lower()
    text = re.sub(r"[^a-z0-9]+", "-", text)
    text = re.sub(r"-{2,}", "-", text).strip("-")
    return text or "item"


def upsert_tool(
    conn: sqlite3.Connection,
    name: str,
    description: str | None = None,
    website_url: str | None = None,
) -> int:
    """Insert or update a tool by its normalized slug and return its ID."""
    clean_name = " ".join(name.strip().split())
    tool_slug = slugify(clean_name)

    conn.execute(
        """
        INSERT INTO tools (slug, name, description, website_url)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(slug) DO UPDATE SET
            name = excluded.name,
            description = COALESCE(excluded.description, tools.description),
            website_url = COALESCE(excluded.website_url, tools.website_url),
            updated_at = datetime('now')
        """,
        (tool_slug, clean_name, description, website_url),
    )
    row = conn.execute(
        "SELECT id FROM tools WHERE slug = ?",
        (tool_slug,),
    ).fetchone()
    if row is None:  # pragma: no cover
        raise RuntimeError(f"Failed to resolve tool id for slug={tool_slug!r}")
    return int(row["id"])


def link_integration_tool(
    conn: sqlite3.Connection,
    integration_id: int,
    tool_id: int,
) -> None:
    """Associate an integration with a tool in the junction table."""
    conn.execute(
        """
        INSERT OR IGNORE INTO integration_tools (integration_id, tool_id)
        VALUES (?, ?)
        """,
        (integration_id, tool_id),
    )


def main() -> None:
    db_file = init_db()
    print(f"Initialized SQLite database at {db_file}")


if __name__ == "__main__":
    main()
