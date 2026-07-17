import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import type { ReactNode } from "react";

import { setAccessToken, setRefreshHandler, setUnauthorizedHandler } from "@/api/client";

// The refresh token is a bearer secret (branch 03) -- localStorage is the
// pragmatic choice for a take-home; a production app would prefer an
// httpOnly cookie to keep it out of JS reach entirely. The access token
// stays in memory only (never persisted) since it's short-lived and
// re-derived from the refresh token on reload.
// Module-level dedup guard: refresh tokens rotate single-use on the server
// (app/auth/router.py revokes the old token inside the same transaction that
// validates it). Two concurrent refresh calls — e.g. a page-reload silent
// refresh racing with a 401-triggered refresh from a query that fires before
// the first refresh completes — would both send the same stored token; the
// second one arrives after the server revoked it, fails, clears localStorage,
// and forces a logout. A simple in-flight guard makes the second caller wait
// on the first call instead of starting a parallel one. See
// Prompts/08-workflow-completeness.md item 12 for the full race description.
let _refreshInFlight: Promise<string | null> | null = null;

const REFRESH_TOKEN_KEY = "flowforge.refresh_token";

interface AuthState {
  accessToken: string | null;
  tenantId: string | null;
  userId: string | null;
  role: string | null;
  email: string | null;
}

interface AuthContextValue extends AuthState {
  isAuthenticated: boolean;
  login: (tenantSlug: string, email: string, password: string) => Promise<void>;
  logout: () => void;
  /** Swaps the stored refresh token for a new access token. Called by the
   * api/client fetch wrapper on a 401, and once on app load. */
  refresh: () => Promise<string | null>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

async function postJson<T>(path: string, body: unknown): Promise<T> {
  const res = await fetch(`/api${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new Error(`${path} failed: HTTP ${res.status}`);
  return res.json() as Promise<T>;
}

interface TokenResponse {
  access_token: string;
  refresh_token: string;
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
      const tokens = await postJson<TokenResponse>("/auth/login", {
        tenant_slug: tenantSlug,
        email,
        password,
      });
      localStorage.setItem(REFRESH_TOKEN_KEY, tokens.refresh_token);
      await applyToken(tokens.access_token);
    },
    [applyToken],
  );

  const logout = useCallback(() => {
    const refreshToken = localStorage.getItem(REFRESH_TOKEN_KEY);
    localStorage.removeItem(REFRESH_TOKEN_KEY);
    setState({ accessToken: null, tenantId: null, userId: null, role: null, email: null });
    if (refreshToken) {
      // Best-effort revoke -- logout should feel instant regardless of
      // whether the network call actually lands.
      void postJson("/auth/logout", { refresh_token: refreshToken }).catch(() => {});
    }
  }, []);

  const refresh = useCallback(async (): Promise<string | null> => {
    if (_refreshInFlight) return _refreshInFlight;
    const refreshToken = localStorage.getItem(REFRESH_TOKEN_KEY);
    if (!refreshToken) return null;
    try {
      _refreshInFlight = postJson<TokenResponse>("/auth/refresh", {
        refresh_token: refreshToken,
      }).then(async (tokens) => {
        localStorage.setItem(REFRESH_TOKEN_KEY, tokens.refresh_token);
        await applyToken(tokens.access_token);
        return tokens.access_token;
      });
      return await _refreshInFlight;
    } catch {
      localStorage.removeItem(REFRESH_TOKEN_KEY);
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
  // refresh token might be -- silently exchange it so a page reload doesn't
  // bounce an already-logged-in user back to the login screen.
  useEffect(() => {
    void refresh();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const value = useMemo<AuthContextValue>(
    () => ({ ...state, isAuthenticated: state.accessToken !== null, login, logout, refresh }),
    [state, login, logout, refresh],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used within AuthProvider");
  return ctx;
}
