export type ThemeMode = "dark" | "light";

export interface UserPreferences {
  theme: ThemeMode;
  default_risk_percent: string;
}

export interface UserProfile {
  id: string;
  email: string;
  display_name: string;
  role: "owner" | "member";
  timezone: string;
  base_currency: string;
  preferences: UserPreferences;
  created_at: string;
  last_login_at: string | null;
}

export interface AuthStatus {
  needs_setup: boolean;
  registration_open: boolean;
}

export interface HealthStatus {
  status: "ok";
  app_name: string;
  environment: string;
  version: string;
}

export interface ReadinessStatus {
  status: "ready" | "degraded";
  environment: string;
  checks: {
    database: "ok" | "error";
    indexes_ready: boolean;
    encryption_configured: boolean;
  };
}

export interface AuditLogItem {
  id: string;
  user_id: string | null;
  action: string;
  resource_type: string;
  resource_id: string | null;
  request_id: string | null;
  ip_hash: string | null;
  metadata: Record<string, unknown>;
  created_at: string;
}

export interface AuditLogList {
  items: AuditLogItem[];
  total: number;
}
