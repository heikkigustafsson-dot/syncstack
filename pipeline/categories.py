"""Fixed 10-category taxonomy for SyncStack automation integrations."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

CategorySlug = Literal[
    "ai-agents",
    "crm-sales",
    "messaging-chat",
    "marketing-social",
    "ecommerce-payments",
    "productivity-docs",
    "data-scraping",
    "devops-cloud",
    "finance-accounting",
    "utilities-webhooks",
]


@dataclass(frozen=True, slots=True)
class Category:
    slug: CategorySlug
    name: str
    description: str
    icon: str


CATEGORIES: tuple[Category, ...] = (
    Category(
        slug="ai-agents",
        name="AI & Agents",
        description="LLMs, autonomous agents, vector databases, speech, and generative AI integrations.",
        icon="bot",
    ),
    Category(
        slug="crm-sales",
        name="CRM & Sales",
        description="Customer relationship management, lead enrichment, outreach, and sales pipeline tools.",
        icon="briefcase",
    ),
    Category(
        slug="messaging-chat",
        name="Messaging & Chat",
        description="Team chat, WhatsApp, Telegram, SMS, email, and omnichannel messaging integrations.",
        icon="message-square",
    ),
    Category(
        slug="marketing-social",
        name="Marketing & Social",
        description="Email marketing, social media publishing, analytics, SEO, and campaign automation.",
        icon="megaphone",
    ),
    Category(
        slug="ecommerce-payments",
        name="E-commerce & Payments",
        description="Online stores, checkout flows, payment gateways, subscriptions, and order fulfillment.",
        icon="shopping-cart",
    ),
    Category(
        slug="productivity-docs",
        name="Productivity & Docs",
        description="Project management, notes, spreadsheets, calendars, PDFs, and knowledge bases.",
        icon="file-text",
    ),
    Category(
        slug="data-scraping",
        name="Data & Scraping",
        description="Web scraping, browser automation, ETL, data extraction, and search APIs.",
        icon="database",
    ),
    Category(
        slug="devops-cloud",
        name="DevOps & Cloud",
        description="CI/CD, cloud infrastructure, containers, monitoring, issue trackers, and security.",
        icon="cloud",
    ),
    Category(
        slug="finance-accounting",
        name="Finance & Accounting",
        description="Invoicing, bookkeeping, ERP, banking, tax, and expense management integrations.",
        icon="landmark",
    ),
    Category(
        slug="utilities-webhooks",
        name="Utilities & Webhooks",
        description="Data transformation, triggers, webhooks, scheduling, parsing, and core workflow helpers.",
        icon="wrench",
    ),
)

assert len(CATEGORIES) == 10, "Taxonomy must contain exactly 10 categories"

CATEGORY_SLUGS: tuple[CategorySlug, ...] = tuple(cat.slug for cat in CATEGORIES)
CATEGORY_MAP: dict[str, Category] = {cat.slug: cat for cat in CATEGORIES}


def is_valid_category(slug: str) -> bool:
    """Return True if slug is one of the 10 fixed categories."""
    return slug in CATEGORY_MAP


def get_category(slug: str) -> Category:
    """Look up a category by slug, raising ValueError if unknown."""
    try:
        return CATEGORY_MAP[slug]
    except KeyError as exc:
        valid = ", ".join(CATEGORY_SLUGS)
        raise ValueError(f"Unknown category_slug {slug!r}. Expected one of: {valid}") from exc
