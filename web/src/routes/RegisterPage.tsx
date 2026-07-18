import { useState } from "react";
import type { FormEvent } from "react";
import { Link, Navigate, useNavigate } from "react-router-dom";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { ErrorState, errorMessage } from "@/components/ErrorState";
import { useAuth } from "@/lib/auth-context";

function slugify(text: string): string {
  return text
    .toLowerCase()
    .replace(/[^a-z0-9-]+/g, "-")
    .replace(/^-+|-+$/g, "");
}

export function RegisterPage() {
  const { isAuthenticated, login } = useAuth();
  const navigate = useNavigate();
  const [tenantName, setTenantName] = useState("");
  const [tenantSlug, setTenantSlug] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  if (isAuthenticated) {
    return <Navigate to="/" replace />;
  }

  const handleTenantNameChange = (value: string) => {
    setTenantName(value);
    if (!tenantSlug || tenantSlug === slugify(tenantName)) {
      setTenantSlug(slugify(value));
    }
  };

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      const res = await fetch("/api/auth/register", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          tenant_name: tenantName,
          tenant_slug: tenantSlug,
          admin_email: email,
          admin_password: password,
        }),
      });
      if (!res.ok) {
        let msg = `Registration failed: HTTP ${res.status}`;
        try {
          const body = await res.json();
          if (typeof body?.detail === "string") msg = body.detail;
        } catch {}
        throw new Error(msg);
      }
      // /auth/register already set the refresh cookie via Set-Cookie (same
      // as /auth/login) -- no refresh_token in the JSON body to store
      // anymore. The follow-up login() call re-derives full auth state the
      // normal way.
      await login(tenantSlug, email, password);
      navigate("/", { replace: true });
    } catch (err) {
      setError(errorMessage(err) || "Registration failed. Please try again.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="flex min-h-screen items-center justify-center bg-muted/30">
      <form onSubmit={onSubmit} className="w-full max-w-sm space-y-4 rounded-lg border bg-card p-6 shadow-sm">
        <div>
          <h1 className="text-lg font-semibold">Create your tenant</h1>
          <p className="text-sm text-muted-foreground">Set up a new FlowForge organization.</p>
        </div>
        {error && <ErrorState message={error} />}
        <div className="space-y-2">
          <Input
            placeholder="Organization name"
            value={tenantName}
            onChange={(e) => handleTenantNameChange(e.target.value)}
            required
          />
          <Input
            placeholder="Slug (auto-generated)"
            value={tenantSlug}
            onChange={(e) => setTenantSlug(e.target.value.replace(/[^a-z0-9-]/g, "").toLowerCase())}
            pattern="^[a-z0-9-]+$"
            required
          />
          <Input
            placeholder="Admin email"
            type="email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            required
          />
          <Input
            placeholder="Admin password (min 4 chars)"
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            required
            minLength={4}
          />
        </div>
        <Button type="submit" className="w-full" disabled={submitting}>
          {submitting ? "Creating..." : "Create tenant & sign in"}
        </Button>
        <p className="text-center text-xs text-muted-foreground">
          Already have an account?{" "}
          <Link to="/login" className="underline">Sign in</Link>
        </p>
      </form>
    </div>
  );
}
