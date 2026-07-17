// A bounded curl-command parser (not a full shell lexer) for the HTTP
// step form's "import from curl" action -- see
// Prompts/08-workflow-completeness.md item 5. Handles the flags that
// matter for populating method/url/headers/body: -X/--request, -H/--header
// (repeatable), -d/--data/--data-raw/--data-binary (implies POST if no
// method given), -u/--user (Basic auth -> an Authorization header), and
// the bare URL. Kept dependency-free and pure so it's directly
// unit-testable, same pattern as builder-state.ts.

export interface ParsedCurl {
  method: string;
  url: string;
  headers: Record<string, string>;
  body: unknown;
}

function tokenize(command: string): string[] {
  const tokens: string[] = [];
  let current = "";
  let quote: '"' | "'" | null = null;

  for (let i = 0; i < command.length; i++) {
    const ch = command[i];
    if (quote) {
      if (ch === quote) {
        quote = null;
      } else if (ch === "\\" && command[i + 1] === quote) {
        current += quote;
        i++;
      } else {
        current += ch;
      }
    } else if (ch === '"' || ch === "'") {
      quote = ch;
    } else if (ch === "\\" && command[i + 1] === "\n") {
      i++; // line-continuation backslash -- common in copy-pasted curl commands
    } else if (/\s/.test(ch)) {
      if (current) {
        tokens.push(current);
        current = "";
      }
    } else {
      current += ch;
    }
  }
  if (current) tokens.push(current);
  return tokens;
}

export function parseCurlCommand(input: string): ParsedCurl {
  const tokens = tokenize(input.trim());
  let method: string | null = null;
  let url: string | null = null;
  const headers: Record<string, string> = {};
  let bodyRaw: string | null = null;
  let basicAuth: string | null = null;

  for (let i = 0; i < tokens.length; i++) {
    const t = tokens[i];
    if (t === "curl") continue;

    if (t === "-X" || t === "--request") {
      method = tokens[++i];
    } else if (t === "-H" || t === "--header") {
      const header = tokens[++i] ?? "";
      const idx = header.indexOf(":");
      if (idx > -1) headers[header.slice(0, idx).trim()] = header.slice(idx + 1).trim();
    } else if (t === "-d" || t === "--data" || t === "--data-raw" || t === "--data-binary") {
      bodyRaw = tokens[++i];
      if (!method) method = "POST";
    } else if (t === "-u" || t === "--user") {
      basicAuth = tokens[++i];
    } else if (t.startsWith("-")) {
      // Unrecognized flag (e.g. -s, --compressed, --location) -- skip it.
      // Deliberately does NOT skip a following value, since most curl
      // boolean flags don't take one; the handful that do (rare in a
      // pasted single-request command) would misparse, but silently
      // dropping an unknown flag is safer than eating the next real token.
    } else if (!url && /^https?:\/\//.test(t)) {
      url = t;
    }
  }

  if (basicAuth) {
    headers["Authorization"] = `Basic ${btoa(basicAuth)}`;
  }

  if (!url) {
    throw new Error("No URL found in the curl command.");
  }

  let body: unknown = null;
  if (bodyRaw) {
    try {
      body = JSON.parse(bodyRaw);
    } catch {
      body = bodyRaw; // not JSON -- keep the raw string rather than fail the whole import
    }
  }

  return { method: method ?? "GET", url, headers, body };
}
