/**
 * Demo identity fallbacks.
 *
 * These values are only shown when authentication is disabled (demo mode).
 * Once a user is signed in, every component reads the real session through
 * `useAuth()` — never these constants.
 */

export interface CurrentUser {
  name: string;
  role: string;
  initials: string;
}

export interface Tenant {
  name: string;
  id: string;
  status: string;
}

export const CURRENT_USER: CurrentUser = {
  name: 'Piyush Sharma',
  role: 'Admin',
  initials: 'PS',
};

export const TENANT: Tenant = {
  name: 'Kohinoor Realtors',
  id: '001',
  status: 'Online',
};

/** First name used in the home greeting, e.g. "Hi Piyush," */
export function getGreetingName(): string {
  return CURRENT_USER.name.split(' ')[0] ?? CURRENT_USER.name;
}

export function initialsFromName(name: string): string {
  const parts = name
    .trim()
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2);
  if (parts.length === 0) return '?';
  return parts.map((part) => part[0]?.toUpperCase() ?? '').join('');
}

const ROLE_LABELS: Record<string, string> = {
  owner: 'Owner',
  admin: 'Admin',
  manager: 'Manager',
  employee: 'Employee',
  viewer: 'Viewer',
  broker: 'Broker',
};

export function formatRole(role: string | null | undefined): string {
  if (!role) return CURRENT_USER.role;
  return (
    ROLE_LABELS[role] ??
    role.charAt(0).toUpperCase() + role.slice(1).replace(/_/g, ' ')
  );
}
