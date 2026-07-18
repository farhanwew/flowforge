import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import type { ReactNode } from "react";

import { setAccessToken, setRefreshHandler, setUnauthorizedHandler } from "@/api/client";

// The refresh token lives in an HttpOnly, Secure, SameSite=Strict cookie
// (Path=/api/auth, set by the server via Set-Cookie -- see
// backend/app/auth/router.py) -- never readable from JS, never touched by
// this module at all. The access token stays in memory only (never
// persisted) since it's short-lived and re-derived from the refresh cookie
// on reload. See Prompts/20-httponly-refresh-cookie.md: this replaces an
// earlier localStorage-based design that had a real race -- a client's own
// page reload could destroy the JS context between the server committing a
// token rotation and the client persisting the new token, reading back a
// now-revoked token on the next load and forcing a logout. A cookie set via
// Set-Cookie is persisted by the browser as part of handling the response
// itself, with no JS callback needing to run, so that race can't happen.
//
// Module-level dedup guard: refresh tokens still rotate single-use on the
// server. Two concurrent refresh calls within the same page load (e.g. a
// 401-triggered refresh from one query racing another) would otherwise both
// hit the endpoint; the second would arrive after the server already
// rotated the cookie out from under it. A simple in-flight guard makes the
// second caller wait on the first call instead of starting a parallel one.
// See Prompts/08-workflow-completeness.md item 12 for the full race
// description (predates the cookie move, but the same guard still helps).
let _refreshInFlight: Promise<string | null> | null = null;

interface AuthState {
  accessToken: string | null;
  tenantId: string | null;
  userId: string | null;
  role: string | null;
  email: string | null;
}

interface AuthContextValue extends AuthState {
  isAuthenticated: boolean;
  /** True only during the very first silent-refresh attempt on app load
   * (see the mount effect below). RequireAuth waits on this instead of
   * deciding "not authenticated" the instant accessToken is still null --
   * without it, every hard refresh of a protected route flash-redirected
   * to /login and immediately back, since accessToken starts null and the
   * silent refresh that would populate it hasn't had a chance to resolve
   * yet on that very first render. */
  isBootstrapping: boolean;
  login: (tenantSlug: string, email: string, password: string) => Promise<void>;
  logout: () => void;
  /** Swaps the refresh cookie for a new access token. Called by the
   * api/client fetch wrapper on a 401, and once on app load. */
  refresh: () => Promise<string | null>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

async function postJson<T>(path: string, body?: unknown): Promise<T> {
  const res = await fetch(`/api${path}`, {
    method: "POST",
    // Explicit, not relying on fetch's "same-origin" default -- this is
    // what actually sends/receives the HttpOnly refresh cookie on these
    // /api/auth/* calls.
    credentials: "same-origin",
    headers: body !== undefined ? { "Content-Type": "application/json" } : undefined,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  if (!res.ok) {
    let message = `${path} failed: HTTP ${res.status}`;
    try {
      const errorBody = await res.json();
      if (typeof errorBody?.detail === "string") message = errorBody.detail;
    } catch {
      // non-JSON response (e.g. nginx error page) -- keep the raw message
    }
    throw new Error(message);
  }
  return res.json() as Promise<T>;
}

interface AccessTokenResponse {
  access_token: string;
  token_type: string;
}

interface MeResponse {
  user_id: string;
  tenant_id: string;
  email: string;
  role: string;
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<AuthState>({
    accessToken: null,
    tenantId: null,
    userId: null,
    role: null,
    email: null,
  });
  const [isBootstrapping, setIsBootstrapping] = useState(true);

  const applyToken = useCallback(async (accessToken: string): Promise<void> => {
    const me = await fetch("/api/auth/me", {
      headers: { Authorization: `Bearer ${accessToken}` },
    });
    if (!me.ok) throw new Error(`auth/me failed: HTTP ${me.status}`);
    const profile = (await me.json()) as MeResponse;
    setState({
      accessToken,
      tenantId: profile.tenant_id,
      userId: profile.user_id,
      role: profile.role,
      email: profile.email,
    });
  }, []);

  const login = useCallback(
    async (tenantSlug: string, email: string, password: string) => {
      const tokens = await postJson<AccessTokenResponse>("/auth/login", {
        tenant_slug: tenantSlug,
        email,
        password,
      });
      // No refresh_token in the response body anymore -- the server set it
      // via Set-Cookie already, as part of this same response.
      await applyToken(tokens.access_token);
    },
    [applyToken],
  );

  const logout = useCallback(() => {
    setState({ accessToken: null, tenantId: null, userId: null, role: null, email: null });
    // Best-effort revoke -- logout should feel instant regardless of
    // whether the network call actually lands. No body needed: the cookie
    // travels automatically, and the server clears it via delete_cookie.
    void postJson("/auth/logout").catch(() => {});
  }, []);

  const refresh = useCallback(async (): Promise<string | null> => {
    if (_refreshInFlight) return _refreshInFlight;
    try {
      _refreshInFlight = postJson<AccessTokenResponse>("/auth/refresh").then(async (tokens) => {
        await applyToken(tokens.access_token);
        return tokens.access_token;
      });
      return await _refreshInFlight;
    } catch {
      // No refresh cookie, or it's invalid/expired -- nothing to clear
      // client-side (there's no localStorage entry to remove anymore).
      setState({ accessToken: null, tenantId: null, userId: null, role: null, email: null });
      return null;
    } finally {
      _refreshInFlight = null;
    }
  }, [applyToken]);

  useEffect(() => {
    setAccessToken(state.accessToken);
  }, [state.accessToken]);

  // Registered once: the api/client module has no React context of its own,
  // so it calls back into these to refresh a token on 401 and to bounce to
  // the login screen if that refresh itself fails.
  useEffect(() => {
    setRefreshHandler(refresh);
    setUnauthorizedHandler(logout);
  }, [refresh, logout]);

  // On load, there's no access token yet (it's never persisted) but a
  // refresh cookie might be -- silently exchange it so a page reload doesn't
  // bounce an already-logged-in user back to the login screen. isBootstrapping
  // stays true until this resolves either way, so RequireAuth can tell "still
  // checking" apart from "actually not logged in".
  useEffect(() => {
    void refresh().finally(() => setIsBootstrapping(false));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const value = useMemo<AuthContextValue>(
    () => ({
      ...state,
      isAuthenticated: state.accessToken !== null,
      isBootstrapping,
      login,
      logout,
      refresh,
    }),
    [state, isBootstrapping, login, logout, refresh],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used within AuthProvider");
  return ctx;
}
