import type { Role } from '@/lib/api/types';

export type Resource =
  | 'overview'
  | 'sites'
  | 'curing'
  | 'workforce'
  | 'stock'
  | 'ripple'
  | 'cash'
  | 'voice'
  | 'cases'
  | 'ledger'
  | 'procurement'
  | 'specs'
  | 'specs_approve'
  | 'tally'
  | 'audit'
  | 'settings'
  | 'people'
  | 'import'
  | 'assumptions';

export type CockpitRoute =
  | '/cockpit'
  | '/cockpit/sites'
  | '/cockpit/workforce'
  | '/cockpit/stock'
  | '/cockpit/ripple'
  | '/cockpit/cash'
  | '/cockpit/voice'
  | '/cockpit/cases'
  | '/cockpit/ledger'
  | '/cockpit/procurement'
  | '/cockpit/specs'
  | '/cockpit/tally'
  | '/cockpit/audit'
  | '/cockpit/settings';

interface RolePolicy {
  defaultRoute: '/cockpit' | '/field';
  visibleRoutes: ReadonlySet<CockpitRoute>;
  editable: ReadonlySet<Resource>;
  readOnly: ReadonlySet<Resource>;
  canManageOrg: boolean;
  seesMoney: boolean;
}

const ROLE_ALIASES: Record<string, Role> = {
  OWNER: 'OWNER',
  PM: 'PM',
  PROJECT_MANAGER: 'PM',
  ENGINEER: 'ENGINEER',
  SITE_ENGINEER: 'ENGINEER',
  ACCOUNTANT: 'ACCOUNTANT',
  SUPERVISOR: 'SUPERVISOR',
  STOREKEEPER: 'STOREKEEPER',
  STORE_KEEPER: 'STOREKEEPER',
};

export function normalizeRole(raw: string | null | undefined): Role {
  if (!raw) return 'SUPERVISOR';
  return ROLE_ALIASES[raw.trim().toUpperCase()] ?? 'SUPERVISOR';
}

const ALL_ROUTES: readonly CockpitRoute[] = [
  '/cockpit',
  '/cockpit/sites',
  '/cockpit/workforce',
  '/cockpit/stock',
  '/cockpit/ripple',
  '/cockpit/cash',
  '/cockpit/voice',
  '/cockpit/cases',
  '/cockpit/ledger',
  '/cockpit/procurement',
  '/cockpit/specs',
  '/cockpit/tally',
  '/cockpit/audit',
  '/cockpit/settings',
];

export const ROLE_POLICY: Record<Role, RolePolicy> = {
  OWNER: {
    defaultRoute: '/cockpit',
    visibleRoutes: new Set(ALL_ROUTES),
    editable: new Set<Resource>([
      'sites',
      'curing',
      'workforce',
      'stock',
      'ripple',
      'cash',
      'voice',
      'cases',
      'ledger',
      'procurement',
      'specs',
      'tally',
      'settings',
      'people',
      'import',
      'assumptions',
    ]),
    readOnly: new Set<Resource>(['audit', 'specs_approve']),
    canManageOrg: true,
    seesMoney: true,
  },
  PM: {
    defaultRoute: '/cockpit',
    visibleRoutes: new Set(ALL_ROUTES.filter((r) => r !== '/cockpit/tally' && r !== '/cockpit/cash')),
    editable: new Set<Resource>([
      'sites',
      'curing',
      'workforce',
      'stock',
      'ripple',
      'voice',
      'cases',
      'procurement',
      'specs',
    ]),
    readOnly: new Set<Resource>(['ledger', 'audit', 'settings', 'specs_approve', 'assumptions']),
    canManageOrg: false,
    seesMoney: true,
  },
  ENGINEER: {
    defaultRoute: '/cockpit',
    visibleRoutes: new Set<CockpitRoute>([
      '/cockpit',
      '/cockpit/sites',
      '/cockpit/workforce',
      '/cockpit/stock',
      '/cockpit/specs',
      '/cockpit/voice',
      '/cockpit/settings',
    ]),
    editable: new Set<Resource>(['curing', 'stock', 'specs', 'specs_approve', 'voice']),
    readOnly: new Set<Resource>(['sites', 'workforce', 'settings']),
    canManageOrg: false,
    seesMoney: true,
  },
  ACCOUNTANT: {
    defaultRoute: '/cockpit',
    visibleRoutes: new Set<CockpitRoute>([
      '/cockpit',
      '/cockpit/cash',
      '/cockpit/procurement',
      '/cockpit/ledger',
      '/cockpit/tally',
      '/cockpit/audit',
      '/cockpit/cases',
      '/cockpit/settings',
    ]),
    editable: new Set<Resource>(['cash', 'procurement', 'ledger', 'tally']),
    readOnly: new Set<Resource>(['cases', 'audit', 'settings', 'assumptions']),
    canManageOrg: false,
    seesMoney: true,
  },
  SUPERVISOR: {
    defaultRoute: '/field',
    visibleRoutes: new Set<CockpitRoute>([
      '/cockpit/sites',
      '/cockpit/workforce',
      '/cockpit/stock',
      '/cockpit/voice',
      '/cockpit/settings',
    ]),
    editable: new Set<Resource>(['workforce', 'stock', 'voice']),
    readOnly: new Set<Resource>(['sites', 'settings']),
    canManageOrg: false,
    seesMoney: false,
  },
  STOREKEEPER: {
    defaultRoute: '/field',
    visibleRoutes: new Set<CockpitRoute>([
      '/cockpit/stock',
      '/cockpit/voice',
      '/cockpit/settings',
    ]),
    editable: new Set<Resource>(['stock', 'voice']),
    readOnly: new Set<Resource>(['settings']),
    canManageOrg: false,
    seesMoney: false,
  },
};

export function visibleRoutes(role: Role | string | null | undefined): ReadonlySet<CockpitRoute> {
  return ROLE_POLICY[normalizeRole(role)].visibleRoutes;
}

export function canEdit(role: Role | string | null | undefined, resource: Resource): boolean {
  if (!role) return false;
  return ROLE_POLICY[normalizeRole(role)].editable.has(resource);
}

export function isReadOnly(role: Role | string | null | undefined, resource: Resource): boolean {
  if (!role) return true;
  const policy = ROLE_POLICY[normalizeRole(role)];
  return policy.readOnly.has(resource) || !policy.editable.has(resource);
}

export function isOwnerRole(role: Role | string | null | undefined): boolean {
  if (!role) return false;
  return ROLE_POLICY[normalizeRole(role)].canManageOrg;
}

export function defaultRouteForRole(role: Role | string | null | undefined): '/cockpit' | '/field' {
  return ROLE_POLICY[normalizeRole(role)].defaultRoute;
}

/** Matches a concrete pathname (including dynamic segments like `/cockpit/cases/[id]`). */
export function matchCockpitRoute(pathname: string): CockpitRoute | null {
  const clean = pathname.split('?')[0]?.replace(/\/+$/, '') || '/cockpit';
  if (clean === '/cockpit') return '/cockpit';
  for (const route of ALL_ROUTES) {
    if (route !== '/cockpit' && (clean === route || clean.startsWith(`${route}/`))) {
      return route;
    }
  }
  return null;
}

export function isRouteAllowed(role: Role | string | null | undefined, pathname: string): boolean {
  if (!role) return true;
  const matched = matchCockpitRoute(pathname);
  if (!matched) return true;
  return ROLE_POLICY[normalizeRole(role)].visibleRoutes.has(matched);
}

/** Fallback route when a user manually visits a restricted cockpit URL. */
export function redirectTargetForRole(role: Role | string | null | undefined): string {
  const normalized = normalizeRole(role);
  const policy = ROLE_POLICY[normalized];
  if (policy.defaultRoute === '/field') return '/field';
  return policy.visibleRoutes.has('/cockpit') ? '/cockpit' : '/cockpit/settings';
}

export type Section =
  | 'finance'
  | 'ripple'
  | 'cases'
  | 'approvals'
  | 'invariants'
  | 'assumptions'
  | 'procurement';

const FINANCE_ROLES: ReadonlySet<Role> = new Set(['OWNER', 'ACCOUNTANT']);
const MANAGER_OR_FINANCE_ROLES: ReadonlySet<Role> = new Set(['OWNER', 'PM', 'ACCOUNTANT']);

/** Matches backend `@query(MONEY)` endpoints (`/cash/runway`, `/obligations`, `/tally/*`). */
export function canViewFinance(role: Role | string | null | undefined): boolean {
  if (!role) return false;
  return FINANCE_ROLES.has(normalizeRole(role));
}

/** Widget/section visibility matching backend query guards and `visibleRoutes`. */
export function canViewSection(role: Role | string | null | undefined, section: Section): boolean {
  if (!role) return false;
  const normalized = normalizeRole(role);
  const routes = ROLE_POLICY[normalized].visibleRoutes;
  switch (section) {
    case 'finance':
      return FINANCE_ROLES.has(normalized);
    case 'ripple':
      return routes.has('/cockpit/ripple');
    case 'cases':
    case 'approvals':
      return routes.has('/cockpit/cases');
    case 'invariants':
    case 'assumptions':
    case 'procurement':
      return MANAGER_OR_FINANCE_ROLES.has(normalized);
  }
}
