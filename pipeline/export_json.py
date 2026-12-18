"""Export published integrations, category statistics, and tools to static JSON files."""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pipeline.categories import CATEGORIES
from pipeline.db import ROOT_DIR, db_session, init_db

DEFAULT_EXPORT_DIR = ROOT_DIR / "web" / "src" / "data"
DEFAULT_PUBLIC_DIR = ROOT_DIR / "web" / "public"
DEFAULT_SITE_URL = "https://syncstack.dev"


@dataclass(slots=True)
class ExportStats:
    integrations_count: int
    categories_count: int
    tools_count: int
    out_dir: Path
    public_dir: Path


def get_export_dir(out_dir: Path | str | None = None) -> Path:
    if out_dir is not None:
        resolved = Path(out_dir)
    else:
        env_dir = os.getenv("EXPORT_DIR")
        resolved = Path(env_dir) if env_dir else DEFAULT_EXPORT_DIR

    if not resolved.is_absolute():
        resolved = ROOT_DIR / resolved
    return resolved


def get_public_dir(public_dir: Path | str | None = None) -> Path:
    if public_dir is not None:
        resolved = Path(public_dir)
    else:
        env_dir = os.getenv("PUBLIC_DIR")
        resolved = Path(env_dir) if env_dir else DEFAULT_PUBLIC_DIR

    if not resolved.is_absolute():
        resolved = ROOT_DIR / resolved
    return resolved


def get_site_url() -> str:
    return os.getenv("SITE_URL", DEFAULT_SITE_URL).rstrip("/")


def parse_json_field(raw: str | None, fallback: Any) -> Any:
    if not raw:
        return fallback
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return fallback


def fetch_published_integrations(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT
            i.id,
            i.source_id,
            i.slug,
            i.platform,
            i.package_name,
            i.name,
            i.version,
            i.description,
            i.npm_url,
            i.repo_url,
            i.homepage_url,
            i.author,
            i.license,
            i.keywords_json,
            i.weekly_downloads,
            i.quality_score,
            i.popularity_score,
            i.fetched_at,
            i.enriched_at,
            gc.seo_title,
            gc.meta_description,
            gc.category_slug,
            gc.difficulty,
            gc.estimated_time_minutes,
            gc.summary,
            gc.prerequisites_json,
            gc.setup_steps_json,
            gc.use_cases_json,
            gc.platform_comparison_json,
            gc.model_name
        FROM integrations i
        INNER JOIN generated_content gc ON gc.integration_id = i.id
        WHERE i.status = 'published'
        ORDER BY i.weekly_downloads DESC, i.slug ASC
        """
    ).fetchall()

    tool_rows = conn.execute(
        """
        SELECT
            it.integration_id,
            t.slug,
            t.name
        FROM integration_tools it
        INNER JOIN tools t ON t.id = it.tool_id
        INNER JOIN integrations i ON i.id = it.integration_id
        WHERE i.status = 'published'
        ORDER BY t.name ASC
        """
    ).fetchall()

    tools_by_integration: dict[int, list[dict[str, str]]] = defaultdict(list)
    for trow in tool_rows:
        tools_by_integration[int(trow["integration_id"])].append(
            {"slug": str(trow["slug"]), "name": str(trow["name"])}
        )

    integrations: list[dict[str, Any]] = []
    for row in rows:
        integration_id = int(row["id"])
        integrations.append(
            {
                "id": integration_id,
                "source_id": row["source_id"],
                "slug": row["slug"],
                "platform": row["platform"],
                "package_name": row["package_name"],
                "name": row["name"],
                "version": row["version"],
                "description": row["description"],
                "npm_url": row["npm_url"],
                "repo_url": row["repo_url"],
                "homepage_url": row["homepage_url"],
                "author": row["author"],
                "license": row["license"],
                "keywords": parse_json_field(row["keywords_json"], []),
                "weekly_downloads": int(row["weekly_downloads"] or 0),
                "quality_score": row["quality_score"],
                "popularity_score": row["popularity_score"],
                "seo_title": row["seo_title"],
                "meta_description": row["meta_description"],
                "category_slug": row["category_slug"],
                "difficulty": row["difficulty"],
                "estimated_time_minutes": int(row["estimated_time_minutes"]),
                "summary": row["summary"],
                "prerequisites": parse_json_field(row["prerequisites_json"], []),
                "setup_steps": parse_json_field(row["setup_steps_json"], []),
                "use_cases": parse_json_field(row["use_cases_json"], []),
                "platform_comparison": parse_json_field(row["platform_comparison_json"], {}),
                "tools": tools_by_integration.get(integration_id, []),
                "model_name": row["model_name"],
                "fetched_at": row["fetched_at"],
                "enriched_at": row["enriched_at"],
            }
        )

    return integrations


def build_category_stats(integrations: list[dict[str, Any]]) -> list[dict[str, Any]]:
    counts: dict[str, int] = defaultdict(int)
    downloads: dict[str, int] = defaultdict(int)
    for item in integrations:
        slug = str(item["category_slug"])
        counts[slug] += 1
        downloads[slug] += int(item["weekly_downloads"])

    return [
        {
            "slug": cat.slug,
            "name": cat.name,
            "description": cat.description,
            "icon": cat.icon,
            "integration_count": counts.get(cat.slug, 0),
            "total_weekly_downloads": downloads.get(cat.slug, 0),
        }
        for cat in CATEGORIES
    ]


def fetch_exported_tools(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT
            t.id,
            t.slug,
            t.name,
            t.description,
            t.website_url,
            i.slug AS integration_slug
        FROM tools t
        INNER JOIN integration_tools it ON it.tool_id = t.id
        INNER JOIN integrations i ON i.id = it.integration_id
        WHERE i.status = 'published'
        ORDER BY t.name ASC, i.weekly_downloads DESC, i.slug ASC
        """
    ).fetchall()

    grouped: dict[str, dict[str, Any]] = {}
    for row in rows:
        tool_slug = str(row["slug"])
        entry = grouped.get(tool_slug)
        if entry is None:
            entry = {
                "slug": tool_slug,
                "name": row["name"],
                "description": row["description"],
                "website_url": row["website_url"],
                "integration_count": 0,
                "integration_slugs": [],
            }
            grouped[tool_slug] = entry
        entry["integration_slugs"].append(str(row["integration_slug"]))
        entry["integration_count"] = len(entry["integration_slugs"])

    tools = list(grouped.values())
    tools.sort(key=lambda t: (-t["integration_count"], t["name"].lower()))
    return tools


def write_json(path: Path, data: Any, *, compact: bool = False) -> None:
    if compact:
        payload = json.dumps(data, separators=(",", ":"), ensure_ascii=False) + "\n"
    else:
        payload = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    path.write_text(payload, encoding="utf-8")


def build_search_index(
    integrations: list[dict[str, Any]],
    categories: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    category_names = {str(cat["slug"]): str(cat["name"]) for cat in categories}
    index: list[dict[str, Any]] = []
    for item in integrations:
        slug = str(item["slug"])
        platform = str(item["platform"])
        category_slug = str(item["category_slug"])
        index.append(
            {
                "name": str(item["name"]),
                "slug": slug,
                "platform": platform,
                "package_name": str(item["package_name"]),
                "category_slug": category_slug,
                "category_name": category_names.get(category_slug, category_slug),
                "difficulty": str(item["difficulty"]),
                "weekly_downloads": int(item["weekly_downloads"] or 0),
                "description": str(item["meta_description"] or item["description"] or "")[:180],
                "tools": [str(t["name"]) for t in item.get("tools", [])],
                "url": f"/integrations/{platform}/{slug}",
            }
        )
    return index


def build_llms_txt(
    integrations: list[dict[str, Any]],
    categories: list[dict[str, Any]],
    site_url: str,
) -> str:
    category_names = {str(cat["slug"]): str(cat["name"]) for cat in categories}
    lines: list[str] = [
        "# SyncStack",
        "",
        "> Technical directory of verified workflow automation integrations, community nodes, setup guides, and platform comparisons (n8n, Make, Zapier).",
        "",
        f"Canonical URL: {site_url}",
        f"Published Integrations: {len(integrations)}",
        "",
        "## Categories",
        "",
    ]

    for cat in categories:
        count = int(cat["integration_count"])
        lines.append(
            f"- [{cat['name']}]({site_url}/category/{cat['slug']}): {cat['description']} ({count} published)"
        )

    lines.extend(["", "## Published Integrations", ""])

    if not integrations:
        lines.append("- No integrations published yet.")
    else:
        for item in integrations:
            platform = str(item["platform"])
            slug = str(item["slug"])
            cat_name = category_names.get(str(item["category_slug"]), str(item["category_slug"]))
            desc = str(item["meta_description"] or item["description"] or "").strip()
            lines.append(
                f"- [{item['name']} ({platform})]({site_url}/integrations/{platform}/{slug}) "
                f"— `{item['package_name']}` | {cat_name} | {item['difficulty']} | {desc}"
            )

    lines.extend(
        [
            "",
            "## Policies & Discovery",
            "",
            f"- [Sitemap]({site_url}/sitemap-index.xml)",
            f"- [Search Index JSON]({site_url}/search-index.json)",
            f"- [Disclaimer]({site_url}/disclaimer)",
            f"- [Privacy Policy]({site_url}/privacy)",
            f"- [Terms of Use]({site_url}/terms)",
            "",
        ]
    )

    return "\n".join(lines)


def run_export(
    db_path: Path | str | None = None,
    out_dir: Path | str | None = None,
    public_dir: Path | str | None = None,
) -> ExportStats:
    """Export published integrations, categories, tools, search-index.json, and llms.txt."""
    init_db(db_path)
    target_dir = get_export_dir(out_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    target_public_dir = get_public_dir(public_dir)
    target_public_dir.mkdir(parents=True, exist_ok=True)

    with db_session(db_path) as conn:
        integrations = fetch_published_integrations(conn)
        categories = build_category_stats(integrations)
        tools = fetch_exported_tools(conn)

    write_json(target_dir / "integrations.json", integrations)
    write_json(target_dir / "categories.json", categories)
    write_json(target_dir / "tools.json", tools)

    search_index = build_search_index(integrations, categories)
    write_json(target_public_dir / "search-index.json", search_index, compact=True)

    llms_txt = build_llms_txt(integrations, categories, get_site_url())
    (target_public_dir / "llms.txt").write_text(llms_txt, encoding="utf-8")

    return ExportStats(
        integrations_count=len(integrations),
        categories_count=len(categories),
        tools_count=len(tools),
        out_dir=target_dir,
        public_dir=target_public_dir,
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Export published integrations, categories, tools, search-index.json, and llms.txt."
    )
    parser.add_argument(
        "--db",
        type=Path,
        default=None,
        help="Optional path to SQLite database file.",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=None,
        help=f"Output directory for JSON files (default: {DEFAULT_EXPORT_DIR}).",
    )
    parser.add_argument(
        "--public-dir",
        type=Path,
        default=None,
        help=f"Output directory for search-index.json and llms.txt (default: {DEFAULT_PUBLIC_DIR}).",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    stats = run_export(
        db_path=args.db,
        out_dir=args.out_dir,
        public_dir=args.public_dir,
    )
    print(
        f"Exported to {stats.out_dir} and {stats.public_dir}: "
        f"{stats.integrations_count} integrations, "
        f"{stats.categories_count} categories, "
        f"{stats.tools_count} tools"
    )


if __name__ == "__main__":
    main()
