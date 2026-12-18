"""Fetch popular n8n-nodes-* packages from the npm Registry API into SQLite."""

from __future__ import annotations

import argparse
import json
import logging
import re
import sqlite3
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pipeline.db import db_session, init_db, slugify

logger = logging.getLogger(__name__)

NPM_SEARCH_URL = "https://registry.npmjs.org/-/v1/search"
NPM_REGISTRY_URL = "https://registry.npmjs.org"
NPM_DOWNLOADS_URL = "https://api.npmjs.org/downloads/point/last-week"

DEFAULT_LIMIT = 50
DEFAULT_MIN_README_LENGTH = 300
SEARCH_PAGE_SIZE = 100
REQUEST_DELAY_SECONDS = 0.15


@dataclass(slots=True)
class FetchStats:
    candidates_inspected: int = 0
    inserted: int = 0
    skipped_existing: int = 0
    rejected_short_readme: int = 0
    rejected_no_downloads: int = 0
    errors: int = 0


def is_n8n_node_package(package_name: str) -> bool:
    """Return True if package_name is an unscoped or scoped n8n-nodes-* package."""
    if package_name.startswith("n8n-nodes-"):
        return True
    if package_name.startswith("@") and "/" in package_name:
        _, unscoped = package_name.split("/", 1)
        return unscoped.startswith("n8n-nodes-")
    return False


def clean_package_slug(package_name: str) -> str:
    """Strip the n8n-nodes- prefix (and scope punctuation) to produce a clean URL slug."""
    name = package_name.strip().lower()
    if name.startswith("@") and "/" in name:
        scope, pkg = name[1:].split("/", 1)
        pkg = re.sub(r"^n8n-nodes-", "", pkg)
        scope_slug = slugify(scope)
        pkg_slug = slugify(pkg)
        if not pkg_slug or pkg_slug == scope_slug:
            return scope_slug
        if not scope_slug or pkg_slug.startswith(f"{scope_slug}-"):
            return pkg_slug
        return f"{scope_slug}-{pkg_slug}"
    return slugify(re.sub(r"^n8n-nodes-", "", name))


def make_display_name(package_name: str, clean_slug: str) -> str:
    """Create a human-readable fallback title from the cleaned slug."""
    words = [part for part in clean_slug.split("-") if part]
    if not words:
        return package_name
    return " ".join(word.upper() if len(word) <= 2 else word.capitalize() for word in words)


def resolve_unique_slug(conn: sqlite3.Connection, base_slug: str) -> str:
    """Ensure slug uniqueness across integrations without colliding with other packages."""
    candidate = base_slug
    suffix = 2
    while conn.execute("SELECT 1 FROM integrations WHERE slug = ?", (candidate,)).fetchone():
        candidate = f"{base_slug}-{suffix}"
        suffix += 1
    return candidate


def extract_author(raw_author: Any) -> str | None:
    if isinstance(raw_author, str):
        return raw_author.strip() or None
    if isinstance(raw_author, dict):
        name = raw_author.get("name")
        if isinstance(name, str) and name.strip():
            return name.strip()
    return None


def extract_repo_url(raw_repo: Any) -> str | None:
    url: str | None = None
    if isinstance(raw_repo, str):
        url = raw_repo
    elif isinstance(raw_repo, dict):
        raw_url = raw_repo.get("url")
        if isinstance(raw_url, str):
            url = raw_url
    if not url:
        return None
    url = url.strip()
    if url.startswith("git+"):
        url = url[4:]
    if url.endswith(".git"):
        url = url[:-4]
    return url or None


def fetch_top_n8n_packages(client: httpx.Client, limit: int) -> list[dict[str, Any]]:
    """Query npm search API sorted by popularity and return up to `limit` n8n-nodes-* entries."""
    results: list[dict[str, Any]] = []
    seen: set[str] = set()
    offset = 0
    max_pages = max(5, (limit // SEARCH_PAGE_SIZE) + 5)

    for _ in range(max_pages):
        if len(results) >= limit:
            break

        params = {
            "text": "n8n-nodes-",
            "size": SEARCH_PAGE_SIZE,
            "from": offset,
            "popularity": "1.0",
            "quality": "0.0",
            "maintenance": "0.0",
        }
        response = client.get(NPM_SEARCH_URL, params=params)
        response.raise_for_status()
        payload = response.json()
        objects = payload.get("objects") or []
        if not objects:
            break

        for item in objects:
            pkg = item.get("package") or {}
            pkg_name = pkg.get("name")
            if not isinstance(pkg_name, str) or pkg_name in seen:
                continue
            if not is_n8n_node_package(pkg_name):
                continue
            seen.add(pkg_name)
            results.append(item)
            if len(results) >= limit:
                break

        offset += len(objects)
        if len(objects) < SEARCH_PAGE_SIZE:
            break

    return results


def fetch_packument(client: httpx.Client, package_name: str) -> dict[str, Any]:
    """Fetch full npm package metadata (including README)."""
    encoded = quote(package_name, safe="")
    response = client.get(f"{NPM_REGISTRY_URL}/{encoded}")
    response.raise_for_status()
    return response.json()


def fetch_weekly_downloads(client: httpx.Client, package_name: str) -> int:
    """Fetch last-week npm download count for a package."""
    encoded = quote(package_name, safe="")
    response = client.get(f"{NPM_DOWNLOADS_URL}/{encoded}")
    if response.status_code == 404:
        return 0
    response.raise_for_status()
    data = response.json()
    downloads = data.get("downloads", 0)
    return int(downloads) if isinstance(downloads, int) else 0


def run_fetch(
    limit: int = DEFAULT_LIMIT,
    min_readme_length: int = DEFAULT_MIN_README_LENGTH,
    db_path: Path | str | None = None,
) -> FetchStats:
    """Fetch popular n8n-nodes-* packages from npm and insert qualifying rows as status='raw'."""
    init_db(db_path)
    stats = FetchStats()

    headers = {
        "Accept": "application/json",
        "User-Agent": "syncstack-pipeline/1.0 (+https://github.com/syncstack)",
    }

    with httpx.Client(timeout=20.0, headers=headers, follow_redirects=True) as client:
        candidates = fetch_top_n8n_packages(client, limit=limit)
        logger.info("Found %d popular n8n-nodes-* candidates from npm", len(candidates))

        with db_session(db_path) as conn:
            for item in candidates:
                stats.candidates_inspected += 1
                pkg = item.get("package") or {}
                score = item.get("score") or {}
                detail = score.get("detail") or {}

                package_name = str(pkg["name"])
                source_id = f"npm:{package_name}"

                existing = conn.execute(
                    "SELECT id FROM integrations WHERE source_id = ?",
                    (source_id,),
                ).fetchone()
                if existing is not None:
                    stats.skipped_existing += 1
                    logger.debug("Skipping existing package: %s", package_name)
                    continue

                try:
                    weekly_downloads = fetch_weekly_downloads(client, package_name)
                    if weekly_downloads <= 0:
                        stats.rejected_no_downloads += 1
                        logger.info("Rejected %s: no weekly downloads", package_name)
                        continue

                    packument = fetch_packument(client, package_name)
                    readme = str(packument.get("readme") or "").strip()
                    if len(readme) < min_readme_length:
                        stats.rejected_short_readme += 1
                        logger.info(
                            "Rejected %s: README too short (%d < %d chars)",
                            package_name,
                            len(readme),
                            min_readme_length,
                        )
                        continue

                    base_slug = clean_package_slug(package_name)
                    unique_slug = resolve_unique_slug(conn, base_slug)
                    display_name = make_display_name(package_name, base_slug)

                    dist_tags = packument.get("dist-tags") or {}
                    latest_version = dist_tags.get("latest") or pkg.get("version")
                    versions = packument.get("versions") or {}
                    latest_meta = versions.get(latest_version, {}) if isinstance(versions, dict) else {}

                    links = pkg.get("links") or {}
                    npm_url = links.get("npm") or f"https://www.npmjs.com/package/{package_name}"
                    repo_url = (
                        extract_repo_url(packument.get("repository"))
                        or extract_repo_url(latest_meta.get("repository"))
                        or links.get("repository")
                    )
                    homepage_url = (
                        packument.get("homepage")
                        or latest_meta.get("homepage")
                        or links.get("homepage")
                    )
                    author = (
                        extract_author(packument.get("author"))
                        or extract_author(latest_meta.get("author"))
                        or extract_author(pkg.get("author"))
                    )
                    license_name = packument.get("license") or latest_meta.get("license")
                    if isinstance(license_name, dict):
                        license_name = license_name.get("type")

                    keywords = packument.get("keywords") or pkg.get("keywords") or []
                    if not isinstance(keywords, list):
                        keywords = []
                    keywords = [str(k).strip() for k in keywords if isinstance(k, str) and k.strip()]

                    description = packument.get("description") or pkg.get("description")
                    quality_score = detail.get("quality")
                    popularity_score = detail.get("popularity")

                    conn.execute(
                        """
                        INSERT INTO integrations (
                            source_id,
                            slug,
                            platform,
                            package_name,
                            name,
                            version,
                            description,
                            readme,
                            npm_url,
                            repo_url,
                            homepage_url,
                            author,
                            license,
                            keywords_json,
                            weekly_downloads,
                            quality_score,
                            popularity_score,
                            status
                        )
                        VALUES (?, ?, 'n8n', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'raw')
                        """,
                        (
                            source_id,
                            unique_slug,
                            package_name,
                            display_name,
                            str(latest_version) if latest_version else None,
                            str(description).strip() if isinstance(description, str) else None,
                            readme,
                            str(npm_url) if npm_url else None,
                            str(repo_url) if repo_url else None,
                            str(homepage_url) if isinstance(homepage_url, str) else None,
                            author,
                            str(license_name) if isinstance(license_name, str) else None,
                            json.dumps(keywords, ensure_ascii=False),
                            weekly_downloads,
                            float(quality_score) if isinstance(quality_score, (int, float)) else None,
                            float(popularity_score) if isinstance(popularity_score, (int, float)) else None,
                        ),
                    )
                    stats.inserted += 1
                    logger.info(
                        "Inserted raw integration: %s (slug=%s, downloads=%d, readme=%d chars)",
                        package_name,
                        unique_slug,
                        weekly_downloads,
                        len(readme),
                    )
                except httpx.HTTPError as exc:
                    stats.errors += 1
                    logger.warning("HTTP error while fetching %s: %s", package_name, exc)
                except Exception as exc:
                    stats.errors += 1
                    logger.exception("Unexpected error while processing %s: %s", package_name, exc)

                time.sleep(REQUEST_DELAY_SECONDS)

    return stats


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Fetch top n8n-nodes-* packages from npm Registry API into SQLite."
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=DEFAULT_LIMIT,
        help=f"Number of top n8n-nodes-* packages to inspect (default: {DEFAULT_LIMIT}).",
    )
    parser.add_argument(
        "--min-readme-length",
        type=int,
        default=DEFAULT_MIN_README_LENGTH,
        help=f"Minimum README character length (default: {DEFAULT_MIN_README_LENGTH}).",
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
    stats = run_fetch(
        limit=args.limit,
        min_readme_length=args.min_readme_length,
        db_path=args.db,
    )
    print(
        f"Fetch complete: inspected={stats.candidates_inspected}, "
        f"inserted={stats.inserted}, skipped_existing={stats.skipped_existing}, "
        f"rejected_short_readme={stats.rejected_short_readme}, "
        f"rejected_no_downloads={stats.rejected_no_downloads}, errors={stats.errors}"
    )


if __name__ == "__main__":
    main()
