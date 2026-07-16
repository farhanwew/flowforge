import createClient from "openapi-fetch";
import type { Middleware } from "openapi-fetch";

import type { paths } from "./schema";

// A module-level singleton so every hook shares one client, instead of each
// hook constructing its own (which would each need its own auth wiring).
// Since this file has no access to React context, AuthProvider pushes the
// current access token in via `setAccessToken` (see the effect in
// AuthProvider) rather than the client reaching up into context itself.
let currentAccessToken: string | null = null;
let onUnauthorized: (() => void) | null = null;

export function setAccessToken(token: string | null): void {
  currentAccessToken = token;
}

/** Called once from AuthProvider; invoked when a request comes back 401
 * even after the client's own refresh-and-retry (see middleware below) --
 * i.e. the refresh itself failed, so the user needs to log in again. */
export function setUnauthorizedHandler(handler: () => void): void {
  onUnauthorized = handler;
}

/** Set by AuthProvider so the client can retry a 401 exactly once after a
 * successful token refresh, without every hook having to handle that
 * dance itself. */
let refreshAccessToken: (() => Promise<string | null>) | null = null;
export function setRefreshHandler(handler: () => Promise<string | null>): void {
  refreshAccessToken = handler;
}

const authMiddleware: Middleware = {
  async onRequest({ request }) {
    if (currentAccessToken) {
      request.headers.set("Authorization", `Bearer ${currentAccessToken}`);
    }
    return request;
  },
  async onResponse({ request, response }) {
    if (response.status !== 401 || !refreshAccessToken) return response;
    const newToken = await refreshAccessToken();
    if (!newToken) {
      onUnauthorized?.();
      return response;
    }
    // Retry the original request once with the freshly refreshed token.
    const retryRequest = request.clone();
    retryRequest.headers.set("Authorization", `Bearer ${newToken}`);
    return fetch(retryRequest);
  },
};

// No baseUrl: the generated `paths` already include the "/api" prefix
// (FastAPI mounts every router with prefix="/api"), and both the Vite dev
// proxy and nginx (prod) forward "/api/*" same-origin -- an explicit
// baseUrl of "/api" here would double it to "/api/api/...".
export const api = createClient<paths>({});
api.use(authMiddleware);
