"""Enrich raw n8n integrations with Gemini Flash using strict Pydantic Structured Outputs."""

from __future__ import annotations

import argparse
import json
import logging
import os
import sqlite3
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from google import genai
from google.genai import types
from pydantic import BaseModel, Field

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pipeline.categories import CATEGORIES, CategorySlug, is_valid_category
from pipeline.db import db_session, get_connection, init_db, link_integration_tool, upsert_tool

logger = logging.getLogger(__name__)

DEFAULT_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
MAX_README_CHARS = 12_000


class PlatformComparison(BaseModel):
    n8n: str = Field(
        description="How this integration works in n8n and its main strengths (self-hosting, custom nodes, cost)."
    )
    make: str = Field(
        description="How Make (Integromat) compares for this integration or workflow."
    )
    zapier: str = Field(
        description="How Zapier compares for this integration or workflow."
    )


class EnrichmentResult(BaseModel):
    is_valid_integration: bool = Field(
        description="True if this is a genuine, usable n8n integration package; False for spam, boilerplate, starter templates, empty tests, or deprecated stubs."
    )
    rejection_reason: str | None = Field(
        default=None,
        description="Required concise explanation when is_valid_integration is False; null otherwise.",
    )
    seo_title: str = Field(
        description="Clear SEO-friendly title (50-65 chars) describing the n8n integration."
    )
    meta_description: str = Field(
        description="Compelling meta description (130-160 chars) summarizing the integration value."
    )
    category_slug: CategorySlug = Field(
        description="Exactly one slug from the fixed 10-category taxonomy."
    )
    detected_tools: list[str] = Field(
        default_factory=list,
        description="List of external SaaS apps, APIs, services, or protocols connected by this package (e.g. ['WhatsApp', 'OpenAI']). Exclude 'n8n' itself.",
    )
    difficulty: Literal["beginner", "intermediate", "advanced"] = Field(
        description="Estimated setup difficulty for an automation builder."
    )
    estimated_time_minutes: int = Field(
        ge=1,
        le=240,
        description="Estimated minutes needed to install, authenticate, and run a first workflow.",
    )
    summary: str = Field(
        description="2-4 sentence technical overview of what this integration does and who it is for."
    )
    prerequisites: list[str] = Field(
        default_factory=list,
        description="Concrete prerequisites such as API keys, accounts, webhooks, or self-hosted n8n requirements.",
    )
    setup_steps: list[str] = Field(
        default_factory=list,
        description="Ordered, actionable setup steps to install and configure the node in n8n.",
    )
    use_cases: list[str] = Field(
        default_factory=list,
        description="3-5 practical automation use cases enabled by this integration.",
    )
    platform_comparison: PlatformComparison = Field(
        description="Brief, accurate comparison of running this integration on n8n vs Make vs Zapier."
    )


@dataclass(slots=True)
class EnrichStats:
    processed: int = 0
    published: int = 0
    rejected: int = 0
    errors: int = 0


def build_system_instruction() -> str:
    categories_block = "\n".join(
        f"- {cat.slug}: {cat.name} — {cat.description}" for cat in CATEGORIES
    )
    return (
        "You are a senior automation architect and technical SEO editor for SyncStack, "
        "a directory of n8n community integrations.\n\n"
        "Analyze the npm package metadata and README carefully and return a strictly valid JSON "
        "object matching the requested schema.\n\n"
        "Validation rules:\n"
        "- Set is_valid_integration=false if the package is an n8n starter template, hello-world "
        "example, empty boilerplate, spam, test package, or lacks enough real information to describe "
        "an actual integration.\n"
        "- Otherwise set is_valid_integration=true and fill all content fields accurately based ONLY "
        "on the provided package details and README (do not fabricate unsupported features).\n"
        "- Exclude 'n8n' itself from detected_tools; include only the external services/APIs/tools.\n"
        "- Choose category_slug strictly from these 10 categories:\n"
        f"{categories_block}\n"
    )


def build_user_prompt(row: sqlite3.Row) -> str:
    readme = str(row["readme"] or "")
    if len(readme) > MAX_README_CHARS:
        readme = readme[:MAX_README_CHARS] + "\n\n[README truncated]"

    keywords = row["keywords_json"] or "[]"
    return (
        f"Package Name: {row['package_name']}\n"
        f"Slug: {row['slug']}\n"
        f"Platform: {row['platform']}\n"
        f"Version: {row['version'] or 'unknown'}\n"
        f"Weekly Downloads: {row['weekly_downloads']}\n"
        f"Description: {row['description'] or ''}\n"
        f"Keywords: {keywords}\n"
        f"Repository: {row['repo_url'] or ''}\n"
        f"Homepage: {row['homepage_url'] or ''}\n\n"
        f"--- README ---\n{readme}\n"
    )


def enrich_single_integration(
    client: genai.Client,
    model_name: str,
    system_instruction: str,
    row: sqlite3.Row,
) -> EnrichmentResult:
    """Call Gemini Flash with strict Pydantic structured output schema."""
    response = client.models.generate_content(
        model=model_name,
        contents=build_user_prompt(row),
        config=types.GenerateContentConfig(
            system_instruction=system_instruction,
            response_mime_type="application/json",
            response_schema=EnrichmentResult,
            temperature=0.2,
        ),
    )

    if response.parsed is not None and isinstance(response.parsed, EnrichmentResult):
        return response.parsed
    if not response.text:
        raise ValueError("Empty response text from Gemini API")
    return EnrichmentResult.model_validate_json(response.text)


def save_enrichment_result(
    conn: sqlite3.Connection,
    integration_id: int,
    result: EnrichmentResult,
    model_name: str,
) -> str:
    """Persist structured enrichment output to SQLite and return the new status."""
    if not result.is_valid_integration:
        reason = (result.rejection_reason or "Rejected by LLM quality check").strip()
        conn.execute(
            """
            UPDATE integrations
            SET status = 'rejected',
                rejection_reason = ?,
                readme = NULL,
                enriched_at = datetime('now'),
                updated_at = datetime('now')
            WHERE id = ?
            """,
            (reason, integration_id),
        )
        return "rejected"

    if not is_valid_category(result.category_slug):
        raise ValueError(f"Invalid category_slug returned by model: {result.category_slug!r}")

    conn.execute(
        """
        INSERT INTO generated_content (
            integration_id,
            seo_title,
            meta_description,
            category_slug,
            difficulty,
            estimated_time_minutes,
            summary,
            prerequisites_json,
            setup_steps_json,
            use_cases_json,
            platform_comparison_json,
            model_name
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(integration_id) DO UPDATE SET
            seo_title = excluded.seo_title,
            meta_description = excluded.meta_description,
            category_slug = excluded.category_slug,
            difficulty = excluded.difficulty,
            estimated_time_minutes = excluded.estimated_time_minutes,
            summary = excluded.summary,
            prerequisites_json = excluded.prerequisites_json,
            setup_steps_json = excluded.setup_steps_json,
            use_cases_json = excluded.use_cases_json,
            platform_comparison_json = excluded.platform_comparison_json,
            model_name = excluded.model_name,
            updated_at = datetime('now')
        """,
        (
            integration_id,
            result.seo_title.strip(),
            result.meta_description.strip(),
            result.category_slug,
            result.difficulty,
            result.estimated_time_minutes,
            result.summary.strip(),
            json.dumps(result.prerequisites, ensure_ascii=False),
            json.dumps(result.setup_steps, ensure_ascii=False),
            json.dumps(result.use_cases, ensure_ascii=False),
            json.dumps(result.platform_comparison.model_dump(), ensure_ascii=False),
            model_name,
        ),
    )

    conn.execute(
        "DELETE FROM integration_tools WHERE integration_id = ?",
        (integration_id,),
    )
    seen_tools: set[str] = set()
    for tool_name in result.detected_tools:
        cleaned = " ".join(tool_name.strip().split())
        if not cleaned or cleaned.lower() == "n8n":
            continue
        key = cleaned.lower()
        if key in seen_tools:
            continue
        seen_tools.add(key)
        tool_id = upsert_tool(conn, cleaned)
        link_integration_tool(conn, integration_id, tool_id)

    conn.execute(
        """
        UPDATE integrations
        SET status = 'published',
            rejection_reason = NULL,
            readme = NULL,
            enriched_at = datetime('now'),
            updated_at = datetime('now')
        WHERE id = ?
        """,
        (integration_id,),
    )
    return "published"


def run_enrich(
    limit: int | None = None,
    model_name: str = DEFAULT_MODEL,
    db_path: Path | str | None = None,
) -> EnrichStats:
    """Enrich pending status='raw' integrations using Gemini Flash."""
    init_db(db_path)
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError(
            "GEMINI_API_KEY is not set. Copy .env.example to .env and configure your key."
        )

    client = genai.Client(api_key=api_key)
    system_instruction = build_system_instruction()
    stats = EnrichStats()

    with db_session(db_path) as conn:
        query = (
            "SELECT * FROM integrations WHERE status = 'raw' "
            "ORDER BY weekly_downloads DESC, id ASC"
        )
        params: tuple[object, ...] = ()
        if limit is not None:
            query += " LIMIT ?"
            params = (limit,)
        rows = conn.execute(query, params).fetchall()

    logger.info("Found %d raw integration(s) to enrich using %s", len(rows), model_name)

    for row in rows:
        integration_id = int(row["id"])
        package_name = str(row["package_name"])
        stats.processed += 1

        try:
            result = enrich_single_integration(
                client=client,
                model_name=model_name,
                system_instruction=system_instruction,
                row=row,
            )
            with db_session(db_path) as conn:
                new_status = save_enrichment_result(
                    conn=conn,
                    integration_id=integration_id,
                    result=result,
                    model_name=model_name,
                )
            if new_status == "published":
                stats.published += 1
                logger.info(
                    "Published %s -> category=%s, tools=%s",
                    package_name,
                    result.category_slug,
                    result.detected_tools,
                )
            else:
                stats.rejected += 1
                logger.info(
                    "Rejected %s -> %s",
                    package_name,
                    result.rejection_reason,
                )
        except Exception as exc:
            stats.errors += 1
            logger.exception("Failed to enrich %s: %s", package_name, exc)

    if stats.published > 0 or stats.rejected > 0:
        vacuum_database(db_path)

    return stats


def vacuum_database(db_path: Path | str | None = None) -> None:
    """Compact the SQLite database file to reclaim space freed by cleared READMEs."""
    logger.info("Running VACUUM to compact SQLite database")
    conn = get_connection(db_path)
    try:
        conn.isolation_level = None
        conn.execute("VACUUM;")
    finally:
        conn.close()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Enrich raw integrations in SQLite using Gemini Flash Structured Outputs."
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Maximum number of raw rows to process (e.g. --limit 5 for testing).",
    )
    parser.add_argument(
        "--model",
        type=str,
        default=DEFAULT_MODEL,
        help=f"Gemini model name (default: {DEFAULT_MODEL}).",
    )
    parser.add_argument(
        "--db",
        type=Path,
        default=None,
        help="Optional path to SQLite database file.",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Enable debug logging.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
    )
    stats = run_enrich(
        limit=args.limit,
        model_name=args.model,
        db_path=args.db,
    )
    print(
        f"Enrich complete: processed={stats.processed}, "
        f"published={stats.published}, rejected={stats.rejected}, errors={stats.errors}"
    )


if __name__ == "__main__":
    main()
