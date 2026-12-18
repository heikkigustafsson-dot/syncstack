import integrationsData from '../data/integrations.json';
import categoriesData from '../data/categories.json';
import toolsData from '../data/tools.json';

export interface ToolRef {
  slug: string;
  name: string;
}

export interface PlatformComparison {
  n8n?: string;
  make?: string;
  zapier?: string;
}

export interface Integration {
  id: number;
  source_id: string;
  slug: string;
  platform: string;
  package_name: string;
  name: string;
  version: string | null;
  description: string | null;
  npm_url: string | null;
  repo_url: string | null;
  homepage_url: string | null;
  author: string | null;
  license: string | null;
  keywords: string[];
  weekly_downloads: number;
  quality_score: number | null;
  popularity_score: number | null;
  seo_title: string;
  meta_description: string;
  category_slug: string;
  difficulty: 'beginner' | 'intermediate' | 'advanced';
  estimated_time_minutes: number;
  summary: string;
  prerequisites: string[];
  setup_steps: string[];
  use_cases: string[];
  platform_comparison: PlatformComparison;
  tools: ToolRef[];
  model_name: string | null;
  fetched_at: string;
  enriched_at: string | null;
}

export interface Category {
  slug: string;
  name: string;
  description: string;
  icon: string;
  integration_count: number;
  total_weekly_downloads: number;
}

export interface Tool {
  slug: string;
  name: string;
  description: string | null;
  website_url: string | null;
  integration_count: number;
  integration_slugs: string[];
}

export interface BreadcrumbItem {
  name: string;
  url: string;
}

export type HealthStatus = 'Active' | 'Aging' | 'Stale';

export interface PackageHealth {
  status: HealthStatus;
  detail: string;
  dotClass: string;
  badgeClass: string;
}

export const SITE_NAME = 'SyncStack';
export const SITE_URL = 'https://syncstack.dev';
export const CONTACT_EMAIL = 'contact@syncstack.dev';

export function getIntegrations(): Integration[] {
  return integrationsData as Integration[];
}

export function getCategories(): Category[] {
  return categoriesData as Category[];
}

export function getTools(): Tool[] {
  return toolsData as Tool[];
}

export function getCategoryBySlug(slug: string): Category | undefined {
  return getCategories().find((c) => c.slug === slug);
}

export function getIntegrationsByCategory(categorySlug: string): Integration[] {
  return getIntegrations().filter((item) => item.category_slug === categorySlug);
}

export function getRelatedIntegrations(current: Integration, limit = 6): Integration[] {
  const all = getIntegrations().filter(
    (item) => !(item.platform === current.platform && item.slug === current.slug)
  );
  const currentTools = new Set(current.tools.map((t) => t.slug));

  const scored = all.map((item) => {
    let score = 0;
    if (item.category_slug === current.category_slug) score += 100;
    for (const t of item.tools) {
      if (currentTools.has(t.slug)) score += 30;
    }
    score += Math.min(item.weekly_downloads / 1000, 25);
    return { item, score };
  });

  scored.sort((a, b) => b.score - a.score || b.item.weekly_downloads - a.item.weekly_downloads);
  return scored.slice(0, limit).map((s) => s.item);
}

export function getMonogram(name: string): string {
  const cleaned = name.replace(/[^a-zA-Z0-9\s-]/g, ' ').trim();
  const words = cleaned.split(/[\s-]+/).filter(Boolean);
  if (words.length >= 2 && words[0].toLowerCase() !== words[1].toLowerCase()) {
    return (words[0][0] + words[1][0]).toUpperCase();
  }
  const single = words[0] || 'SS';
  return single.slice(0, 2).toUpperCase();
}

export function formatDownloads(count: number): string {
  if (count >= 1_000_000) return `${(count / 1_000_000).toFixed(1)}M`;
  if (count >= 10_000) return `${(count / 1_000).toFixed(1)}k`;
  return count.toLocaleString('en-US');
}

export function formatDifficulty(difficulty: Integration['difficulty']): string {
  return difficulty.charAt(0).toUpperCase() + difficulty.slice(1);
}

export function getDifficultyBadgeClass(difficulty: Integration['difficulty']): string {
  switch (difficulty) {
    case 'beginner':
      return 'bg-emerald-50 text-emerald-700 border-emerald-200';
    case 'intermediate':
      return 'bg-amber-50 text-amber-700 border-amber-200';
    case 'advanced':
      return 'bg-rose-50 text-rose-700 border-rose-200';
  }
}

export function getPackageHealth(integration: Integration): PackageHealth {
  const rawDate = integration.enriched_at || integration.fetched_at;
  const parsed = rawDate ? Date.parse(rawDate.replace(' ', 'T') + (rawDate.includes('T') ? '' : 'Z')) : NaN;
  const daysSinceUpdate = Number.isNaN(parsed)
    ? 0
    : Math.max(0, Math.floor((Date.now() - parsed) / (1000 * 60 * 60 * 24)));

  const downloads = integration.weekly_downloads ?? 0;
  const quality = integration.quality_score ?? 0.5;

  if (daysSinceUpdate <= 180 && (downloads >= 100 || quality >= 0.6)) {
    return {
      status: 'Active',
      detail: `${formatDownloads(downloads)} weekly npm downloads`,
      dotClass: 'bg-emerald-500',
      badgeClass: 'bg-emerald-50 text-emerald-800 border-emerald-200',
    };
  }

  if (daysSinceUpdate <= 365 || downloads >= 20) {
    return {
      status: 'Aging',
      detail: 'Moderate recent maintenance activity',
      dotClass: 'bg-amber-500',
      badgeClass: 'bg-amber-50 text-amber-800 border-amber-200',
    };
  }

  return {
    status: 'Stale',
    detail: 'Low recent activity — verify compatibility before production use',
    dotClass: 'bg-rose-500',
    badgeClass: 'bg-rose-50 text-rose-800 border-rose-200',
  };
}

export interface ProsAndCons {
  pros: string[];
  cons: string[];
}

export function getProsAndCons(integration: Integration): ProsAndCons {
  const pros: string[] = [];
  const cons: string[] = [];

  if (integration.platform === 'n8n') {
    pros.push('Supports self-hosted execution with full data ownership and predictable infrastructure cost.');
  }
  if (integration.weekly_downloads >= 1000) {
    pros.push(`Proven community adoption (${formatDownloads(integration.weekly_downloads)} weekly downloads on npm).`);
  } else {
    pros.push('Dedicated native node eliminates manual HTTP request boilerplate.');
  }
  if (integration.license) {
    pros.push(`Published under the ${integration.license} license with transparent package metadata.`);
  }
  if (integration.estimated_time_minutes <= 15) {
    pros.push(`Fast initial configuration (~${integration.estimated_time_minutes} min setup).`);
  }

  if (integration.difficulty === 'advanced') {
    cons.push('Requires advanced credential or cloud IAM configuration before first run.');
  } else if (integration.difficulty === 'intermediate') {
    cons.push('Requires API credentials and basic familiarity with workflow node parameters.');
  } else {
    cons.push('Community node updates depend on the package maintainer rather than core platform releases.');
  }

  if (integration.prerequisites.length >= 3) {
    cons.push(`Needs ${integration.prerequisites.length} prerequisites configured prior to deployment.`);
  } else {
    cons.push('Self-hosted webhook triggers require a publicly reachable HTTPS endpoint.');
  }

  return { pros: pros.slice(0, 3), cons: cons.slice(0, 2) };
}

export interface B2BLink {
  label: string;
  href: string;
  note: string;
}

export function getPrerequisiteB2BLinks(integration: Integration): B2BLink[] {
  const joined = [
    ...integration.prerequisites,
    integration.package_name,
    integration.name,
  ]
    .join(' ')
    .toLowerCase();

  const links: B2BLink[] = [
    {
      label: 'Deploy n8n Cloud',
      href: '/go/n8n-cloud',
      note: 'Managed hosting with zero server maintenance',
    },
    {
      label: 'Self-Host on Hetzner Cloud',
      href: '/go/hetzner',
      note: 'Cost-effective EU/US VPS for Dockerized n8n',
    },
  ];

  if (joined.includes('apify')) {
    links.unshift({
      label: 'Create an Apify Account',
      href: '/go/apify',
      note: 'Get your Apify API token for Actors & scraping',
    });
  } else if (joined.includes('make')) {
    links.push({
      label: 'Try Make.com',
      href: '/go/make',
      note: 'Visual no-code alternative',
    });
  } else {
    links.push({
      label: 'Compare with Make.com',
      href: '/go/make',
      note: 'Visual no-code automation platform',
    });
  }

  return links.slice(0, 3);
}
