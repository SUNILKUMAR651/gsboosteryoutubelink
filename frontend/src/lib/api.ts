"use client";

const DEFAULT_PROD_API = process.env.NEXT_PUBLIC_VERCEL_ENV
  ? "https://gsboosteryoutubelink.onrender.com"
  : "";
const RAW_API_BASE = (process.env.NEXT_PUBLIC_API_BASE_URL || DEFAULT_PROD_API)
  .trim()
  .replace(/\/+$/, "");
export const API_BASE_URL = RAW_API_BASE;
export const API_PREFIX = RAW_API_BASE ? `${RAW_API_BASE}/api/v1` : "/api/v1";

export function buildApiUrl(path: string): string {
  if (/^https?:\/\//i.test(path)) {
    return path;
  }
  const normalized = path.startsWith("/") ? path : `/${path}`;
  if (normalized === "/api/v1" || normalized.startsWith("/api/v1/")) {
    return RAW_API_BASE ? `${RAW_API_BASE}${normalized}` : normalized;
  }
  return `${API_PREFIX}${normalized}`;
}

export function getAuthToken(): string | null {
  if (typeof window === "undefined") return null;
  return window.localStorage.getItem("bv_access_token");
}

export function setAuthSession(accessToken: string, refreshToken: string, user: any) {
  if (typeof window === "undefined") return;
  window.localStorage.setItem("bv_access_token", accessToken);
  window.localStorage.setItem("bv_refresh_token", refreshToken);
  window.localStorage.setItem("bv_user", JSON.stringify(user));
}

export function clearAuthSession() {
  if (typeof window === "undefined") return;
  window.localStorage.removeItem("bv_access_token");
  window.localStorage.removeItem("bv_refresh_token");
  window.localStorage.removeItem("bv_user");
}

export function getStoredUser(): any | null {
  if (typeof window === "undefined") return null;
  const raw = window.localStorage.getItem("bv_user");
  if (!raw) return null;
  try {
    return JSON.parse(raw);
  } catch {
    return null;
  }
}

export async function apiFetch<T = any>(path: string, init: RequestInit = {}): Promise<T> {
  const token = getAuthToken();
  const headers = new Headers(init.headers || {});
  if (!(init.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  if (token && !headers.has("Authorization")) {
    headers.set("Authorization", `Bearer ${token}`);
  }

  const resp = await fetch(buildApiUrl(path), {
    ...init,
    headers,
  });

  if (!resp.ok) {
    let message = `Request failed (${resp.status})`;
    try {
      const errData = await resp.json();
      message = errData.message || errData.detail || message;
    } catch {
      // ignore parse failure
    }
    throw new Error(message);
  }
  return resp.json() as Promise<T>;
}
