export type Account = { id: string; email: string };
export type Session = { user: Account; expires_at: string; csrf_token: string };
export type Period = {
  id: string;
  start_date: string;
  end_date: string | null;
  timezone: string;
  source: string;
  revision: number;
};
export type CyclePage = { items: Period[]; next_cursor: string | null };
export type SymptomInput = { date: string; timezone: string; kind: "cramps" | "pain" | "mood" | "fatigue" | "other"; severity?: number; period_id?: string | null };
export type BleedingInput = { date: string; timezone: string; period_id?: string | null; flow?: "heavy" | "light" | "moderate" | "spotting" | "unknown"; overflow?: boolean; leakage_count?: number; product_type?: "pad" | "tampon" | "cup" | "disc" | "other"; product_change_count?: number; window_start?: string; observation_minutes?: number; window_complete?: boolean };
export type Observation<T> = { id: string; observation: T & { period_id: string | null }; source: string; revision: number };
export type ObservationPage<T> = { items: Observation<T>[]; next_cursor: string | null };
export type ObservationKind = "symptoms" | "bleeding";

export class ApiError extends Error {
  readonly status: number;
  constructor(status: number) {
    super(
      status === 401 ? "Your session has ended. Please sign in again." :
      status === 403 ? "This request was denied. Please refresh and try again." :
      status === 409 ? "This record changed. Refresh your history before trying again." :
      status === 410 ? "This earlier result is no longer available. Refresh your history." :
      status === 422 ? "Please check the information you entered." :
      status === 429 ? "Too many requests. Please wait before trying again." :
      status === 503 ? "The service is temporarily unavailable. Please try again." :
      "Something went wrong. Please try again."
    );
    this.status = status;
  }
}

type RequestOptions = {
  method?: "GET" | "POST" | "PUT" | "DELETE";
  body?: unknown;
  csrf?: string;
  idempotencyKey?: string;
  ifMatch?: number;
  signal?: AbortSignal;
};

export async function requestApi<T>(path: string, options: RequestOptions = {}): Promise<T> {
  if (!path.startsWith("/api/v1/") || path.includes("//")) {
    throw new Error("Invalid API path");
  }
  const method = options.method ?? "GET";
  const publicAuth = path === "/api/v1/auth/register" || path === "/api/v1/auth/login";
  if (method !== "GET" && !publicAuth && !options.csrf) {
    throw new Error("A session CSRF token is required");
  }
  const headers = new Headers({ Accept: "application/json" });
  if (options.body !== undefined) headers.set("Content-Type", "application/json");
  if (options.csrf) headers.set("X-CSRF-Token", options.csrf);
  if (options.idempotencyKey) headers.set("Idempotency-Key", options.idempotencyKey);
  if (options.ifMatch !== undefined) headers.set("If-Match", `"${options.ifMatch}"`);
  let response: Response;
  try {
    response = await fetch(path, {
      method,
      headers,
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
      credentials: "same-origin",
      cache: "no-store",
      signal: options.signal,
    });
  } catch {
    throw new ApiError(503);
  }
  if (!response.ok) throw new ApiError(response.status);
  if (response.status === 204) return undefined as T;
  try {
    return (await response.json()) as T;
  } catch {
    throw new ApiError(503);
  }
}

export const register = (email: string, password: string, key: string) =>
  requestApi<Account>("/api/v1/auth/register", {
    method: "POST", body: { email, password }, idempotencyKey: key,
  });
export const login = (email: string, password: string) =>
  requestApi<Session>("/api/v1/auth/login", { method: "POST", body: { email, password } });
export const currentSession = (signal?: AbortSignal) => requestApi<Session>("/api/v1/auth/session", { signal });
export const logout = (csrf: string) =>
  requestApi<void>("/api/v1/auth/session", { method: "DELETE", csrf });

export function historyQuery(limit: number, cursor?: string, from?: string, through?: string): string {
  const query = new URLSearchParams({ limit: String(limit) });
  if (cursor) query.set("cursor", cursor);
  if (from) query.set("from_date", from);
  if (through) query.set("through_date", through);
  return `/api/v1/cycles?${query.toString()}`;
}
export const cycleHistory = (limit: number, cursor?: string, from?: string, through?: string, signal?: AbortSignal) =>
  requestApi<CyclePage>(historyQuery(limit, cursor, from, through), { signal });

export const startPeriod = (date: string, timezone: string, csrf: string, key: string) =>
  requestApi<Period>("/api/v1/periods", {
    method: "POST", body: { date, timezone }, csrf, idempotencyKey: key,
  });
export const endPeriod = (id: string, date: string, csrf: string, key: string) =>
  requestApi<Period>(`/api/v1/periods/${encodeURIComponent(id)}/end`, {
    method: "PUT", body: { date }, csrf, idempotencyKey: key,
  });
export const correctPeriod = (period: Period, start: string, end: string | null, timezone: string, csrf: string, key: string) =>
  requestApi<Period>(`/api/v1/periods/${encodeURIComponent(period.id)}`, {
    method: "PUT", body: { start_date: start, end_date: end, timezone, expected_revision: period.revision },
    csrf, idempotencyKey: key,
  });
export const deletePeriod = (period: Period, csrf: string, key: string) =>
  requestApi<void>(`/api/v1/periods/${encodeURIComponent(period.id)}`, {
    method: "DELETE", csrf, idempotencyKey: key, ifMatch: period.revision,
  });

export function observationQuery(kind: ObservationKind, limit: number, cursor?: string): string {
  const query = new URLSearchParams({ limit: String(limit) });
  if (cursor) query.set("cursor", cursor);
  return `/api/v1/${kind}?${query.toString()}`;
}
export const observationHistory = <T>(kind: ObservationKind, limit: number, cursor?: string, signal?: AbortSignal) =>
  requestApi<ObservationPage<T>>(observationQuery(kind, limit, cursor), { signal });
export const createObservation = <T extends SymptomInput | BleedingInput>(kind: ObservationKind, input: T, csrf: string, key: string, signal?: AbortSignal) =>
  requestApi<Observation<T>>(`/api/v1/${kind}`, { method: "POST", body: input, csrf, idempotencyKey: key, signal });
export const correctObservation = <T extends SymptomInput | BleedingInput>(kind: ObservationKind, item: Observation<T>, input: T, csrf: string, key: string, signal?: AbortSignal) =>
  requestApi<Observation<T>>(`/api/v1/${kind}/${encodeURIComponent(item.id)}`, { method: "PUT", body: { ...input, expected_revision: item.revision }, csrf, idempotencyKey: key, signal });
export const deleteObservation = <T>(kind: ObservationKind, item: Observation<T>, csrf: string, key: string, signal?: AbortSignal) =>
  requestApi<void>(`/api/v1/${kind}/${encodeURIComponent(item.id)}`, { method: "DELETE", csrf, idempotencyKey: key, ifMatch: item.revision, signal });
