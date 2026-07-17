// Pure condition-row <-> expression-string compiler for the conditional
// step's structured builder UI. Compiles to/from the EXISTING single
// `expression: string` field on ConditionalConfig -- no backend/schema
// change (see Prompts/10-trigger-ux.md). Same pattern as dag-validate.ts:
// no network, directly unit-testable.
//
// Multiple rows are AND-joined. Each row's compiled shape is intentionally
// exact/uniform so expressionToRows can reliably parse it back when
// re-opening an existing conditional step -- anything that doesn't match
// (hand-written OR logic, nested parens, a raw arithmetic expression, etc.)
// falls back to a single raw-text row rather than silently misrepresenting
// it.

export type ConditionOperator =
  | "contains"
  | "not_contains"
  | "starts_with"
  | "ends_with"
  | "is"
  | "is_not"
  | "is_empty"
  | "is_not_empty";

export interface ConditionRow {
  reference: string;
  operator: ConditionOperator;
  value: string;
}

export const OPERATOR_LABELS: Record<ConditionOperator, string> = {
  contains: "contains",
  not_contains: "does not contain",
  starts_with: "starts with",
  ends_with: "ends with",
  is: "is",
  is_not: "is not",
  is_empty: "is empty",
  is_not_empty: "is not empty",
};

/** Operators whose row doesn't need a value input (disabled in the UI). */
export const VALUELESS_OPERATORS = new Set<ConditionOperator>(["is_empty", "is_not_empty"]);

export function emptyRow(reference = ""): ConditionRow {
  return { reference, operator: "is", value: "" };
}

// "Smart literal": bare true/false and numbers compile unquoted (so
// `steps.a.output.status_code == 200` compares numerically, not against
// the string "200"); everything else is a quoted, escaped string literal.
function formatLiteral(value: string): string {
  if (value === "true" || value === "false") return value;
  if (/^-?\d+(\.\d+)?$/.test(value)) return value;
  return JSON.stringify(value);
}

function rowToExpression(row: ConditionRow): string {
  const ref = row.reference;
  switch (row.operator) {
    case "contains":
      return `(${formatLiteral(row.value)} in ${ref})`;
    case "not_contains":
      return `(${formatLiteral(row.value)} not in ${ref})`;
    case "starts_with":
      return `(${ref}.startswith(${formatLiteral(row.value)}))`;
    case "ends_with":
      return `(${ref}.endswith(${formatLiteral(row.value)}))`;
    case "is":
      return `(${ref} == ${formatLiteral(row.value)})`;
    case "is_not":
      return `(${ref} != ${formatLiteral(row.value)})`;
    case "is_empty":
      return `(${ref} == "")`;
    case "is_not_empty":
      return `(${ref} != "")`;
  }
}

export function rowsToExpression(rows: ConditionRow[]): string {
  return rows.map(rowToExpression).join(" and ");
}

const REF = String.raw`[\w.]+`;

function parseLiteral(raw: string): string | null {
  if (raw === "true" || raw === "false") return raw;
  if (/^-?\d+(\.\d+)?$/.test(raw)) return raw;
  const quoted = /^"((?:[^"\\]|\\.)*)"$/.exec(raw);
  if (quoted) {
    try {
      return JSON.parse(raw) as string;
    } catch {
      return null;
    }
  }
  return null;
}

const ROW_PATTERNS: { operator: ConditionOperator; re: RegExp; order: "value-ref" | "ref-value" | "ref-only" }[] = [
  { operator: "is_empty", re: new RegExp(`^(${REF}) == ""$`), order: "ref-only" },
  { operator: "is_not_empty", re: new RegExp(`^(${REF}) != ""$`), order: "ref-only" },
  { operator: "starts_with", re: new RegExp(`^(${REF})\\.startswith\\((.+)\\)$`), order: "ref-value" },
  { operator: "ends_with", re: new RegExp(`^(${REF})\\.endswith\\((.+)\\)$`), order: "ref-value" },
  { operator: "contains", re: new RegExp(`^(.+) in (${REF})$`), order: "value-ref" },
  { operator: "not_contains", re: new RegExp(`^(.+) not in (${REF})$`), order: "value-ref" },
  { operator: "is", re: new RegExp(`^(${REF}) == (.+)$`), order: "ref-value" },
  { operator: "is_not", re: new RegExp(`^(${REF}) != (.+)$`), order: "ref-value" },
];

function parseRow(fragment: string): ConditionRow | null {
  const inner = /^\((.*)\)$/.exec(fragment)?.[1] ?? fragment;
  for (const { operator, re, order } of ROW_PATTERNS) {
    const m = re.exec(inner);
    if (!m) continue;
    if (order === "ref-only") {
      return { reference: m[1], operator, value: "" };
    }
    if (order === "ref-value") {
      const value = parseLiteral(m[2]);
      if (value === null) continue;
      return { reference: m[1], operator, value };
    }
    // value-ref: contains/not_contains, "VALUE" in REF
    const value = parseLiteral(m[1]);
    if (value === null) continue;
    return { reference: m[2], operator, value };
  }
  return null;
}

export type ParsedExpression =
  | { mode: "rows"; rows: ConditionRow[] }
  | { mode: "raw"; expression: string };

/** Best-effort reverse parse -- splits on top-level " and " (only valid
 * because the compiler always wraps every row in its own parens, so " and "
 * never appears inside a row's own text) and tries to match each fragment
 * against a known row shape. Any fragment that doesn't match -- or an
 * expression with no fragments at all (empty string) -- falls back to
 * "raw" mode showing the whole original string in one freeform field,
 * never silently dropping or misrepresenting a hand-written expression. */
export function expressionToRows(expression: string): ParsedExpression {
  const trimmed = expression.trim();
  if (!trimmed) return { mode: "rows", rows: [] };

  // split on ") and (" -- each split consumes both the closing paren of the
  // fragment before it and the opening paren of the fragment after, so
  // every fragment except the first is missing its "(" and every fragment
  // except the last is missing its ")"; add them back below.
  const fragments = trimmed.split(/\)\s+and\s+\(/);
  const rows: ConditionRow[] = [];
  for (let i = 0; i < fragments.length; i++) {
    let fragment = fragments[i];
    if (fragments.length > 1) {
      if (i === 0) fragment = fragment + ")";
      else if (i === fragments.length - 1) fragment = "(" + fragment;
      else fragment = "(" + fragment + ")";
    }
    const row = parseRow(fragment);
    if (!row) return { mode: "raw", expression };
    rows.push(row);
  }
  return { mode: "rows", rows };
}
