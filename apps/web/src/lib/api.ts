import type {
  AuditLogList,
  AuthStatus,
  HealthStatus,
  ReadinessStatus,
  UserPreferences,
  UserProfile,
} from "./types";

export class ApiError extends Error {
  status: number;

  constructor(message: string, status: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`/api/v1${path}`, {
    ...init,
    credentials: "include",
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers ?? {}),
    },
  });

  if (response.status === 204) {
    return undefined as T;
  }

  const contentType = response.headers.get("content-type") ?? "";
  const isJson = contentType.includes("application/json");
  const body = isJson ? await response.json() : null;

  if (!response.ok) {
    const detail =
      body && typeof body === "object" && "detail" in body
        ? String((body as { detail: unknown }).detail)
        : `Request failed (${response.status})`;
    throw new ApiError(detail, response.status);
  }

  return body as T;
}

export function getAuthStatus(): Promise<AuthStatus> {
  return requestJson<AuthStatus>("/auth/status", { cache: "no-store" });
}

export function setupOwner(payload: {
  email: string;
  password: string;
  display_name: string;
  timezone: string;
  base_currency: string;
}): Promise<UserProfile> {
  return requestJson<UserProfile>("/auth/setup", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function loginUser(payload: { email: string; password: string }): Promise<UserProfile> {
  return requestJson<UserProfile>("/auth/login", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function logoutUser(): Promise<void> {
  return requestJson<void>("/auth/logout", {
    method: "POST",
  });
}

export function getMe(): Promise<UserProfile> {
  return requestJson<UserProfile>("/auth/me", { cache: "no-store" });
}

export function updateMe(payload: {
  display_name?: string;
  timezone?: string;
  base_currency?: string;
  preferences?: UserPreferences;
}): Promise<UserProfile> {
  return requestJson<UserProfile>("/auth/me", {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export function getHealth(): Promise<HealthStatus> {
  return requestJson<HealthStatus>("/health", { cache: "no-store" });
}

export function getReadiness(): Promise<ReadinessStatus> {
  return requestJson<ReadinessStatus>("/health/ready", { cache: "no-store" });
}

export function getAuditLogs(limit = 20, offset = 0): Promise<AuditLogList> {
  return requestJson<AuditLogList>(`/audit-logs?limit=${limit}&offset=${offset}`, {
    cache: "no-store",
  });
}
