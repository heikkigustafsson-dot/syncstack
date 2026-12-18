PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS tools (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    slug TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    description TEXT,
    website_url TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS integrations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_id TEXT NOT NULL UNIQUE,
    slug TEXT NOT NULL UNIQUE,
    platform TEXT NOT NULL DEFAULT 'n8n',
    package_name TEXT NOT NULL,
    name TEXT NOT NULL,
    version TEXT,
    description TEXT,
    readme TEXT NOT NULL,
    npm_url TEXT,
    repo_url TEXT,
    homepage_url TEXT,
    author TEXT,
    license TEXT,
    keywords_json TEXT NOT NULL DEFAULT '[]',
    weekly_downloads INTEGER NOT NULL DEFAULT 0,
    quality_score REAL,
    popularity_score REAL,
    status TEXT NOT NULL DEFAULT 'raw' CHECK (status IN ('raw', 'published', 'rejected', 'error')),
    rejection_reason TEXT,
    fetched_at TEXT NOT NULL DEFAULT (datetime('now')),
    enriched_at TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS generated_content (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    integration_id INTEGER NOT NULL UNIQUE REFERENCES integrations(id) ON DELETE CASCADE,
    seo_title TEXT NOT NULL,
    meta_description TEXT NOT NULL,
    category_slug TEXT NOT NULL,
    difficulty TEXT NOT NULL CHECK (difficulty IN ('beginner', 'intermediate', 'advanced')),
    estimated_time_minutes INTEGER NOT NULL,
    summary TEXT NOT NULL,
    prerequisites_json TEXT NOT NULL DEFAULT '[]',
    setup_steps_json TEXT NOT NULL DEFAULT '[]',
    use_cases_json TEXT NOT NULL DEFAULT '[]',
    platform_comparison_json TEXT NOT NULL DEFAULT '{}',
    model_name TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS integration_tools (
    integration_id INTEGER NOT NULL REFERENCES integrations(id) ON DELETE CASCADE,
    tool_id INTEGER NOT NULL REFERENCES tools(id) ON DELETE CASCADE,
    PRIMARY KEY (integration_id, tool_id)
);

CREATE INDEX IF NOT EXISTS idx_integrations_status ON integrations(status);
CREATE INDEX IF NOT EXISTS idx_integrations_platform ON integrations(platform);
CREATE INDEX IF NOT EXISTS idx_generated_category ON generated_content(category_slug);
