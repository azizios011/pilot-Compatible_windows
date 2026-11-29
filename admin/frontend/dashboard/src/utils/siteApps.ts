import { toSentenceCase } from './format.ts'

export type SiteAppChoice = {
  name: string
  title?: string
  repo?: string
  owner?: string
  stars?: number | null
}

export const isFrappeApp = (app: { repo?: string; owner?: string }) => {
  // axeane: the backend supplies the manifest owner; do not hardcode it here.
  const repoOwner = /^https?:\/\/github\.com\/([^/]+)\//i.exec(app.repo || '')?.[1]
  return Boolean(repoOwner && app.owner && repoOwner.toLowerCase() === app.owner.toLowerCase())
}

export const buildSiteAppChoices = (
  registry: SiteAppChoice[] = [],
  benchApps: SiteAppChoice[] = [],
) => {
  const apps = new Map<string, SiteAppChoice>()
  registry.filter((app) => app.name !== 'frappe').forEach((app) => apps.set(app.name, app))
  benchApps
    // Bench-only apps carry no registry title, so this falls back to the folder
    // name - `insights` next to `ERPNext`. Same tidy-up the marketplace does.
    .filter((app) => app.name !== 'frappe' && !apps.has(app.name))
    .forEach((app) =>
      apps.set(app.name, { name: app.name, title: toSentenceCase(app.title || app.name) }),
    )
  // Stars float the flagship apps without a hand-kept list going stale;
  // bench-only apps have none, so they settle alphabetically at the end.
  return [...apps.values()].sort(
    (a, b) =>
      (b.stars ?? -1) - (a.stars ?? -1) || (a.title || a.name).localeCompare(b.title || b.name),
  )
}
