// Client de l'API. Le portail s'authentifie par un cookie httpOnly posé par
// POST /api/session : la clé API n'est jamais accessible au JavaScript de la page.

export class ApiError extends Error {
  constructor(message: string, public status: number) {
    super(message);
  }
}

export async function api<T = void>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  // Exigé par l'API pour toute écriture authentifiée par cookie.
  headers.set("X-Requested-With", "fetch");
  if (init.body) headers.set("Content-Type", "application/json");

  const response = await fetch(path, { ...init, headers });
  if (!response.ok) {
    let detail = `Erreur ${response.status}`;
    try {
      const body = await response.json();
      if (typeof body.detail === "string") detail = body.detail;
      else if (Array.isArray(body.detail)) detail = body.detail.map((d: { msg: string }) => d.msg).join(" ; ");
    } catch {
      /* réponse non JSON : on garde le message générique */
    }
    throw new ApiError(detail, response.status);
  }
  return (response.status === 204 ? undefined : await response.json()) as T;
}

export type Mode = "radius" | "isochrone" | "apl";
export type Transport = "driving" | "cycling" | "walking";

export interface Region {
  code: string;
  label: string;
}

export interface Specialty {
  slug: string;
  label: string;
  has_apl: boolean;
}

export interface Me {
  label: string;
  plan: string;
  plan_label: string;
  is_admin: boolean;
  expires_at: string | null;
  regions: Region[];
  features: { modes: Mode[]; projection: boolean; exports: boolean; history: boolean };
  specialties: Specialty[];
}

export interface Commune {
  insee: string;
  name: string;
  departement: string;
  region: string;
  population: number;
  lat: number;
  lon: number;
  count: number | null;
  value: number | null;
  desert: boolean | null;
}

export interface DesertMap {
  mode: Mode;
  specialty: string;
  threshold: number;
  unit: string;
  years_ahead: number;
  stats: {
    communes: number;
    communes_without_data: number;
    desert_communes: number;
    population: number;
    desert_population: number;
    coverage_pct: number | null;
    practitioners: number;
    practitioners_projected: number;
  };
  communes: Commune[];
}

export interface Practitioner {
  last_name: string;
  first_name: string;
  address: string;
  postal_code: string;
  city: string;
  lat: number;
  lon: number;
}

export interface License {
  key_prefix: string;
  label: string;
  plan: string;
  allowed_regions: string[];
  contact_email: string | null;
  active: boolean;
  created_at: string;
  expires_at: string | null;
  rotated_from: string | null;
}

export interface LicenseSecret {
  api_key: string;
  license: License;
}

export interface AuditEntry {
  at: string;
  actor: string;
  action: string;
  target: string | null;
  details: string | null;
}

export interface DataSource {
  name: string;
  imported_at: string;
  source_date: string | null;
  rows: number;
  details: string | null;
}

export type Level = "commune" | "departement" | "region";

export interface ExploreRow {
  code: string;
  name: string;
  population: number;
  practitioners: number;
  density: number | null;
  // Niveau commune
  departement?: string;
  region?: string;
  value?: number | null;
  desert?: boolean | null;
  // Niveaux département et région
  communes?: number;
  desert_communes?: number;
  desert_population?: number;
  desert_population_pct?: number | null;
}

export interface Explore {
  level: Level;
  threshold: number;
  rows: ExploreRow[];
}

export interface HistoryPoint {
  period: string;
  communes: number;
  desert_communes: number;
  desert_population: number;
  coverage_pct: number | null;
  practitioners: number | null;
}

export interface History {
  points: HistoryPoint[];
}
