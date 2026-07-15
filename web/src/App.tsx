import { useEffect, useState } from "react";

// Walking-skeleton shape. Branch 06 replaces this with generated OpenAPI types.
type Health = { status: string; db: string; version: string };

export function App() {
  const [health, setHealth] = useState<Health | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    fetch("/api/health")
      .then((r) => {
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        return r.json() as Promise<Health>;
      })
      .then(setHealth)
      .catch((e) => setError(String(e)));
  }, []);

  const healthy = health?.status === "ok" && health?.db === "ok";

  return (
    <main
      style={{
        fontFamily: "system-ui, sans-serif",
        maxWidth: 480,
        margin: "10vh auto",
        padding: 24,
      }}
    >
      <h1>FlowForge</h1>
      <p style={{ color: "#666" }}>Walking skeleton — full stack connectivity check.</p>

      <div
        style={{
          marginTop: 24,
          padding: 16,
          borderRadius: 8,
          border: "1px solid #ddd",
          background: healthy ? "#e9f9ee" : "#fdeaea",
        }}
      >
        {error && <span>❌ API unreachable: {error}</span>}
        {!error && !health && <span>⏳ Checking…</span>}
        {health && (
          <span>
            {healthy ? "✅" : "⚠️"} API <b>{health.status}</b> · DB <b>{health.db}</b> ·
            v{health.version}
          </span>
        )}
      </div>
    </main>
  );
}
