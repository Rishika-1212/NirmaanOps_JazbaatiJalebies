import { z } from "zod";
import { presentable } from "./presentable";
import type { Role } from "./types";

/**
 * Unified typed adapter for the NirmaanOps backend.
 *
 * Auth model
 *  - The access token lives in a module variable, exposed to React through
 *    `useSyncExternalStore(session.subscribe, session.get, session.getServer)`.
 *    It is never written to storage, a cookie, or a URL.
 *  - The refresh token is an HttpOnly cookie owned by the backend.
 *  - Responses are passed through `presentable()` so wage/rate/cash redaction
 *    and AC-10 wording guards hold on every screen.
 */

export const API_BASE = "/api/v1";
const DEFAULT_TIMEOUT_MS = 20_000;
const REFRESH_TIMEOUT_MS = 10_000;
const EXPIRY_SKEW_MS = 15_000;

export const API_PATHS = {
  providers: "/auth/providers",
  login: "/auth/login",
  refresh: "/auth/refresh",
  logout: "/auth/logout",
  enrol: "/auth/enrol",
  onboarding: "/onboarding",
  googleStart: "/auth/google/start",
} as const;

export const GOOGLE_SIGN_IN_URL = `${API_BASE}${API_PATHS.googleStart}`;

/* ------------------------------------------------------------------ *
 * Role-based client-side redaction gate
 * ------------------------------------------------------------------ */

let clientRole: Role | null = null;
export function setClientRole(next: Role | null): void {
  clientRole = next;
}

/** Only same-site paths and http(s) links are allowed out of API data. */
export function safeHref(href: string | null | undefined): string | undefined {
  if (!href) return undefined;
  if (href.startsWith("/") && !href.startsWith("//")) return href;
  return /^(https?:|blob:)/i.test(href) ? href : undefined;
}

/* ------------------------------------------------------------------ *
 * Wire schemas (accepts canonical backend shapes seamlessly)
 * ------------------------------------------------------------------ */

const userSchema = z.preprocess(
  (raw) => {
    if (!isRecord(raw)) return raw;
    return {
      ...raw,
      name: typeof raw.name === "string" ? raw.name : typeof raw.full_name === "string" ? raw.full_name : "",
    };
  },
  z.object({
    id: z.string(),
    name: z.string(),
    role: z.string().min(1),
    org_id: z.string().nullish(),
    locale: z.string().nullish(),
  }),
);

const tokenSchema = z.preprocess(
  (raw) => {
    if (!isRecord(raw)) return raw;
    let expiresIn = typeof raw.expires_in === "number" ? raw.expires_in : undefined;
    if (expiresIn === undefined && typeof raw.expires_at === "string") {
      const diff = (Date.parse(raw.expires_at) - Date.now()) / 1000;
      expiresIn = Number.isFinite(diff) && diff > 0 ? diff : 900;
    }
    return { ...raw, expires_in: expiresIn ?? 900 };
  },
  z.object({
    access_token: z.string().min(1),
    expires_in: z.number().positive(),
    user: userSchema,
  }),
);

const providersSchema = z.preprocess(
  (raw) => {
    if (!isRecord(raw)) return raw;
    return {
      google: Boolean(raw.google ?? raw.google_oauth_enabled ?? false),
    };
  },
  z.object({ google: z.boolean().default(false) }),
);

const speakParamsSchema = z.record(z.string(), z.union([z.string(), z.number()]));

const speakFieldsSchema = z.object({
  speak_key: z.string().nullish(),
  speak_params: speakParamsSchema.nullish().catch(null),
  code: z.string().nullish().catch(null),
  message: z.string().nullish().catch(null),
  request_id: z.string().nullish().catch(null),
});

export type SessionUser = z.infer<typeof userSchema>;
export type AuthProviders = z.infer<typeof providersSchema>;
export type SpeakParams = z.infer<typeof speakParamsSchema>;

export type LoginInput = { phone: string } & ({ pin: string } | { password: string });

export type EnrolInput =
  | { code: string; pin: string; secret?: never }
  | { code: string; password: string; secret?: never }
  | { code: string; secret: string };

export interface OnboardingInput {
  org_name: string;
  industry_template: string;
  payroll_cycle: string;
  voice_lang: string;
  owner?: { name: string; phone: string; password: string };
}

export interface RefreshResult {
  user_id: string | null;
}

/* ------------------------------------------------------------------ *
 * speak_key: backend key -> message key
 * ------------------------------------------------------------------ */

export const FALLBACK_KEYS = [
  "network",
  "timeout",
  "session_expired",
  "bad_credentials",
  "forbidden",
  "not_found",
  "conflict",
  "invalid",
  "rate_limited",
  "server",
] as const;

export type FallbackKey = (typeof FALLBACK_KEYS)[number];

export interface SpeakMessage {
  key: string;
  params: SpeakParams;
}

const SPEAK_KEY_PATTERN = /^[a-z0-9_]+(?:\.[a-z0-9_]+)*$/;

function fallbackForStatus(status: number): FallbackKey {
  switch (status) {
    case 403:
      return "forbidden";
    case 404:
      return "not_found";
    case 409:
      return "conflict";
    case 429:
      return "rate_limited";
    default:
      return status >= 400 && status < 500 ? "invalid" : "server";
  }
}

export function mapSpeakKey(
  speakKey: string | null | undefined,
  params: SpeakParams | null | undefined,
  fallback: FallbackKey,
  has: (key: string) => boolean,
): SpeakMessage {
  if (speakKey && SPEAK_KEY_PATTERN.test(speakKey)) {
    const key = `speak.${speakKey}`;
    if (has(key)) return { key, params: params ?? {} };
  }
  return { key: `speak.fallback.${fallback}`, params: {} };
}

/* ------------------------------------------------------------------ *
 * Errors
 * ------------------------------------------------------------------ */

interface ApiErrorInit {
  status: number;
  fallback: FallbackKey;
  code?: string | null;
  message?: string | null;
  speakKey?: string | null;
  speakParams?: SpeakParams | null;
  requestId?: string | null;
  cause?: unknown;
}

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly requestId: string | null;
  private readonly fallback: FallbackKey;
  private readonly speakKey: string | null;
  private readonly speakParams: SpeakParams | null;

  constructor(initOrStatus: ApiErrorInit | number, code?: string, message?: string) {
    const init: ApiErrorInit =
      typeof initOrStatus === "number"
        ? {
            status: initOrStatus,
            fallback: initOrStatus === 0 ? "network" : fallbackForStatus(initOrStatus),
            code: code ?? `http_${initOrStatus}`,
            message: message ?? null,
          }
        : initOrStatus;
    super(
      init.message ?? `API ${init.status || init.fallback}${init.code ? ` (${init.code})` : ""}`,
      { cause: init.cause },
    );
    this.name = "ApiError";
    this.status = init.status;
    this.fallback = init.fallback;
    this.code = init.code ?? `http_${init.status}`;
    this.speakKey = init.speakKey ?? null;
    this.speakParams = init.speakParams ?? null;
    this.requestId = init.requestId ?? null;
  }

  get retryable(): boolean {
    return this.status === 0 || this.status === 429 || this.status >= 500;
  }

  toSpeak(has: (key: string) => boolean): SpeakMessage {
    return mapSpeakKey(this.speakKey, this.speakParams, this.fallback, has);
  }

  get hasSpecificSpeakKey(): string | null {
    return this.speakKey;
  }
}

async function errorFromResponse(
  response: Response,
  unauthorized: FallbackKey = "session_expired",
): Promise<ApiError> {
  let body: unknown = null;
  try {
    body = presentable(await response.json(), clientRole);
  } catch {
    // HTML or empty body; status alone is enough.
  }

  const root = isRecord(body) ? body : {};
  const source = [root.error, root.detail, root].find(isRecord) ?? {};
  const fields = speakFieldsSchema.safeParse(source);
  let msg = fields.data?.message ?? null;
  if (!msg && typeof root.detail === "string") msg = root.detail;
  else if (!msg && Array.isArray(root.detail)) {
    const parts = root.detail.flatMap((item) => {
      const text = (item as { msg?: unknown } | null)?.msg;
      return typeof text === "string" ? [text] : [];
    });
    if (parts.length > 0) msg = parts.join(" ");
  }

  return new ApiError({
    status: response.status,
    fallback: response.status === 401 ? unauthorized : fallbackForStatus(response.status),
    code: fields.data?.code ?? `http_${response.status}`,
    message: msg ?? response.statusText ?? undefined,
    speakKey: fields.data?.speak_key,
    speakParams: fields.data?.speak_params,
    requestId: fields.data?.request_id ?? response.headers.get("x-request-id"),
  });
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/* ------------------------------------------------------------------ *
 * Session store
 * ------------------------------------------------------------------ */

export type SessionState =
  | { status: "unknown"; user: null }
  | { status: "anonymous"; user: null }
  | { status: "authenticated"; user: SessionUser };

const UNKNOWN: SessionState = { status: "unknown", user: null };
const ANONYMOUS: SessionState = { status: "anonymous", user: null };

let accessToken: string | null = null;
let accessTokenExpiresAt = 0;
let state: SessionState = UNKNOWN;
let sessionEpoch = 0;
const listeners = new Set<() => void>();

export const SESSION_HINT_COOKIE = "nirmaan_session";

function writeSessionHint(present: boolean): void {
  const secure = window.location.protocol === "https:" ? "; Secure" : "";
  const maxAge = present ? 60 * 60 * 24 * 30 : 0;
  document.cookie = `${SESSION_HINT_COOKIE}=1; Path=/; Max-Age=${maxAge}; SameSite=Lax${secure}`;
}

export async function getAccessToken(): Promise<string | null> {
  if (state.status === "anonymous") return null;
  const expiring = accessToken === null || Date.now() > accessTokenExpiresAt - EXPIRY_SKEW_MS;
  if (expiring) await refreshSession();
  return accessToken;
}

export function hasSessionHint(): boolean {
  return document.cookie.split("; ").includes(`${SESSION_HINT_COOKIE}=1`);
}

function publish(next: SessionState): void {
  state = next;
  listeners.forEach((listener) => listener());
}

function assertBrowser(): void {
  if (typeof window === "undefined") {
    throw new Error("The API client holds a user session and must only run in the browser.");
  }
}

function adoptToken(token: z.infer<typeof tokenSchema>): SessionUser {
  assertBrowser();
  accessToken = token.access_token;
  accessTokenExpiresAt = Date.now() + token.expires_in * 1000;
  setClientRole(token.user.role as Role);
  writeSessionHint(true);
  publish({ status: "authenticated", user: token.user });
  return token.user;
}

function dropToken(): void {
  accessToken = null;
  accessTokenExpiresAt = 0;
  setClientRole(null);
  writeSessionHint(false);
  publish(ANONYMOUS);
}

export const session = {
  get: (): SessionState => state,
  getServer: (): SessionState => UNKNOWN,
  subscribe(listener: () => void): () => void {
    listeners.add(listener);
    return () => {
      listeners.delete(listener);
    };
  },
};

/* ------------------------------------------------------------------ *
 * Transport
 * ------------------------------------------------------------------ */

let requestLocale = "en";

export function setRequestLocale(locale: string): void {
  requestLocale = locale;
}

async function send(path: string, init: RequestInit, timeoutMs: number): Promise<Response> {
  assertBrowser();
  const controller = new AbortController();
  const caller = init.signal;
  const forwardAbort = () => controller.abort(caller?.reason);
  if (caller?.aborted) forwardAbort();
  else caller?.addEventListener("abort", forwardAbort, { once: true });

  let timedOut = false;
  const timer = setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, timeoutMs);

  try {
    const response = await fetch(`${API_BASE}${path}`, {
      ...init,
      credentials: "same-origin",
      cache: "no-store",
      signal: controller.signal,
    });
    const body = await response.arrayBuffer();
    const nullBody = response.status === 204 || response.status === 205 || response.status === 304;
    return new Response(nullBody ? null : body, {
      status: response.status,
      headers: response.headers,
    });
  } catch (cause) {
    if (caller?.aborted) throw cause;
    throw new ApiError({
      status: 0,
      fallback: timedOut ? "timeout" : "network",
      message: timedOut ? "The request timed out." : "No connection to the server.",
      cause,
    });
  } finally {
    clearTimeout(timer);
    caller?.removeEventListener("abort", forwardAbort);
  }
}

/* ------------------------------------------------------------------ *
 * Refresh (single flight across tabs via Web Locks)
 * ------------------------------------------------------------------ */

let refreshInFlight: Promise<boolean> | null = null;

async function performRefresh(): Promise<boolean> {
  const epoch = sessionEpoch;
  const response = await send(
    API_PATHS.refresh,
    { method: "POST", headers: { Accept: "application/json", "X-Requested-With": "fetch" } },
    REFRESH_TIMEOUT_MS,
  );

  if (epoch !== sessionEpoch) return accessToken !== null;

  if (response.status === 401 || response.status === 403) {
    dropToken();
    return false;
  }
  if (!response.ok) throw await errorFromResponse(response);

  const token = await parseBody(response, tokenSchema);
  adoptToken(token);
  return true;
}

export function refreshSession(): Promise<RefreshResult> {
  refreshInFlight ??= (async (): Promise<boolean> => {
    try {
      if (!navigator.locks) return await performRefresh();
      return await navigator.locks.request("nirmaanops-refresh", performRefresh);
    } finally {
      refreshInFlight = null;
    }
  })();
  return refreshInFlight.then(() => ({ user_id: state.user?.id ?? null }));
}

/* ------------------------------------------------------------------ *
 * Requests
 * ------------------------------------------------------------------ */

export interface RequestOptions<T = unknown> {
  method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
  body?: unknown;
  query?: Record<string, string | number | boolean | null | undefined>;
  schema?: z.ZodType<T>;
  signal?: AbortSignal;
  timeoutMs?: number;
  idempotencyKey?: string;
  anonymous?: boolean;
}

async function parseBody<T>(response: Response, schema?: z.ZodType<T>): Promise<T> {
  if (response.status === 204) return undefined as T;
  let json: unknown;
  try {
    json = await response.json();
  } catch (cause) {
    throw new ApiError({ status: response.status, fallback: "server", code: "bad_json", cause });
  }
  if (!schema) return presentable(json as T, clientRole);
  const parsed = schema.safeParse(json);
  if (!parsed.success) {
    throw new ApiError({
      status: response.status,
      fallback: "server",
      code: "schema_mismatch",
      cause: parsed.error,
    });
  }
  return parsed.data;
}

function buildPath(path: string, query: RequestOptions["query"]): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query ?? {})) {
    if (value !== null && value !== undefined) params.set(key, String(value));
  }
  const search = params.toString();
  return search ? `${path}?${search}` : path;
}

export async function apiRequest<T = unknown>(
  path: string,
  options: RequestOptions<T> = {},
): Promise<T> {
  const { method = "GET", body, query, schema, signal, anonymous = false } = options;
  const timeoutMs = options.timeoutMs ?? DEFAULT_TIMEOUT_MS;
  const isForm = typeof FormData !== "undefined" && body instanceof FormData;
  const url = buildPath(path, query);

  const attempt = (token: string | null): Promise<Response> => {
    const headers = new Headers({
      Accept: "application/json",
      "Accept-Language": requestLocale,
      "X-Requested-With": "fetch",
    });
    if (body !== undefined && !isForm) headers.set("Content-Type", "application/json");
    if (options.idempotencyKey) headers.set("Idempotency-Key", options.idempotencyKey);
    if (token) headers.set("Authorization", `Bearer ${token}`);

    return send(
      url,
      {
        method,
        headers,
        body: body === undefined ? undefined : isForm ? (body as FormData) : JSON.stringify(body),
        signal,
      },
      timeoutMs,
    );
  };

  if (anonymous) {
    const response = await attempt(null);
    if (!response.ok) throw await errorFromResponse(response, "bad_credentials");
    return parseBody(response, schema);
  }

  const expiring = accessToken === null || Date.now() > accessTokenExpiresAt - EXPIRY_SKEW_MS;
  if (state.status !== "anonymous" && expiring) await refreshSession();
  signal?.throwIfAborted();

  const usedToken = accessToken;
  const usedEpoch = sessionEpoch;
  let response = await attempt(usedToken);

  if (response.status === 401 && usedToken !== null && usedEpoch === sessionEpoch) {
    const renewed = accessToken !== usedToken ? accessToken !== null : await refreshSession().then((r) => r.user_id !== null);
    signal?.throwIfAborted();
    if (renewed && usedEpoch === sessionEpoch) response = await attempt(accessToken);
  }

  if (!response.ok) throw await errorFromResponse(response);
  return parseBody(response, schema);
}

/* ------------------------------------------------------------------ *
 * Auth and onboarding
 * ------------------------------------------------------------------ */

export async function restoreSession(): Promise<SessionUser | null> {
  if (state.status === "unknown") await refreshSession();
  return state.user;
}

async function startSession(
  path: string,
  body: unknown,
  idempotencyKey?: string,
): Promise<SessionUser> {
  const token = await apiRequest(path, {
    method: "POST",
    body,
    schema: tokenSchema,
    anonymous: true,
    idempotencyKey,
  });
  sessionEpoch += 1;
  return adoptToken(token);
}

export const authApi = {
  providers: (signal?: AbortSignal): Promise<AuthProviders> =>
    apiRequest(API_PATHS.providers, { schema: providersSchema, anonymous: true, signal }),

  login: (input: LoginInput): Promise<SessionUser> =>
    startSession(API_PATHS.login, {
      phone: input.phone,
      secret: "pin" in input ? input.pin : input.password,
    }),

  enrol: (input: EnrolInput): Promise<SessionUser> =>
    startSession(API_PATHS.enrol, {
      enrol_code: input.code,
      secret: "secret" in input && input.secret !== undefined ? input.secret : "pin" in input ? input.pin : input.password,
    }),

  async logout(): Promise<void> {
    sessionEpoch += 1;
    const token = accessToken;
    dropToken();
    const headers = new Headers({ Accept: "application/json", "X-Requested-With": "fetch" });
    if (token) headers.set("Authorization", `Bearer ${token}`);
    const response = await send(
      API_PATHS.logout,
      { method: "POST", headers, keepalive: true },
      DEFAULT_TIMEOUT_MS,
    );
    if (!response.ok && response.status !== 401) throw await errorFromResponse(response);
  },
};

export const onboardingApi = {
  async complete(input: OnboardingInput, idempotencyKey: string): Promise<SessionUser | null> {
    if (input.owner) return startSession(API_PATHS.onboarding, input, idempotencyKey);
    await apiRequest(API_PATHS.onboarding, { method: "POST", body: input, idempotencyKey });
    await refreshSession();
    return state.user;
  },
};

/* ------------------------------------------------------------------ *
 * Where to go after sign-in
 * ------------------------------------------------------------------ */

const FIELD_ROLES: ReadonlySet<string> = new Set(["SUPERVISOR", "STOREKEEPER", "STORE_KEEPER"]);

export function homeForRole(role: string): "/field" | "/cockpit" {
  return FIELD_ROLES.has(role.toUpperCase()) ? "/field" : "/cockpit";
}

export function destinationFor(user: SessionUser, next?: string | null): string {
  const home = homeForRole(user.role);
  if (home === "/cockpit" && user.org_id === null) return "/onboarding";
  if (next) {
    try {
      const url = new URL(next, "http://internal.invalid");
      const inside = url.pathname === home || url.pathname.startsWith(`${home}/`);
      if (url.origin === "http://internal.invalid" && inside) return `${url.pathname}${url.search}`;
    } catch {
      // Malformed: fall through to default.
    }
  }
  return home;
}
