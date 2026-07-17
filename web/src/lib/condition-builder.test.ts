import { describe, expect, it } from "vitest";

import { expressionToRows, rowsToExpression, type ConditionRow } from "./condition-builder";

describe("rowsToExpression", () => {
  it("compiles a single 'is' row with a string value", () => {
    expect(
      rowsToExpression([{ reference: "steps.a.output.status_code", operator: "is", value: "ok" }]),
    ).toBe('(steps.a.output.status_code == "ok")');
  });

  it("compiles numeric values unquoted", () => {
    expect(
      rowsToExpression([{ reference: "steps.a.output.status_code", operator: "is", value: "200" }]),
    ).toBe("(steps.a.output.status_code == 200)");
  });

  it("compiles boolean-looking values unquoted", () => {
    expect(rowsToExpression([{ reference: "steps.a.output.value", operator: "is", value: "true" }])).toBe(
      "(steps.a.output.value == true)",
    );
  });

  it("compiles contains/not_contains as 'VALUE in REF'", () => {
    expect(
      rowsToExpression([{ reference: "steps.a.output.body", operator: "contains", value: "hello" }]),
    ).toBe('("hello" in steps.a.output.body)');
    expect(
      rowsToExpression([
        { reference: "steps.a.output.body", operator: "not_contains", value: "hello" },
      ]),
    ).toBe('("hello" not in steps.a.output.body)');
  });

  it("compiles starts_with/ends_with as method calls", () => {
    expect(
      rowsToExpression([
        { reference: "steps.a.output.body", operator: "starts_with", value: "prefix" },
      ]),
    ).toBe('(steps.a.output.body.startswith("prefix"))');
    expect(
      rowsToExpression([{ reference: "steps.a.output.body", operator: "ends_with", value: "suffix" }]),
    ).toBe('(steps.a.output.body.endswith("suffix"))');
  });

  it("compiles is_empty/is_not_empty ignoring the value field", () => {
    expect(
      rowsToExpression([{ reference: "steps.a.output.body", operator: "is_empty", value: "ignored" }]),
    ).toBe('(steps.a.output.body == "")');
    expect(
      rowsToExpression([
        { reference: "steps.a.output.body", operator: "is_not_empty", value: "ignored" },
      ]),
    ).toBe('(steps.a.output.body != "")');
  });

  it("AND-joins multiple rows", () => {
    const rows: ConditionRow[] = [
      { reference: "steps.a.output.status_code", operator: "is", value: "200" },
      { reference: "steps.b.output.result", operator: "is_not_empty", value: "" },
    ];
    expect(rowsToExpression(rows)).toBe(
      '(steps.a.output.status_code == 200) and (steps.b.output.result != "")',
    );
  });

  it("escapes quotes and special characters in string literals", () => {
    expect(
      rowsToExpression([
        { reference: "steps.a.output.body", operator: "is", value: 'say "hi"' },
      ]),
    ).toBe('(steps.a.output.body == "say \\"hi\\"")');
  });
});

describe("expressionToRows", () => {
  it("round-trips a single row", () => {
    const rows: ConditionRow[] = [
      { reference: "steps.a.output.status_code", operator: "is", value: "200" },
    ];
    expect(expressionToRows(rowsToExpression(rows))).toEqual({ mode: "rows", rows });
  });

  it("round-trips multiple AND-joined rows of every operator", () => {
    const rows: ConditionRow[] = [
      { reference: "steps.a.output.status_code", operator: "is", value: "200" },
      { reference: "steps.a.output.status_code", operator: "is_not", value: "500" },
      { reference: "steps.a.output.body", operator: "contains", value: "ok" },
      { reference: "steps.a.output.body", operator: "not_contains", value: "error" },
      { reference: "steps.a.output.body", operator: "starts_with", value: "{" },
      { reference: "steps.a.output.body", operator: "ends_with", value: "}" },
      { reference: "steps.a.output.body", operator: "is_empty", value: "" },
      { reference: "steps.a.output.body", operator: "is_not_empty", value: "" },
    ];
    expect(expressionToRows(rowsToExpression(rows))).toEqual({ mode: "rows", rows });
  });

  it("returns empty rows for an empty expression (brand-new conditional step)", () => {
    expect(expressionToRows("")).toEqual({ mode: "rows", rows: [] });
  });

  it("falls back to raw mode for a hand-written expression it can't represent", () => {
    expect(expressionToRows("count > 10")).toEqual({ mode: "raw", expression: "count > 10" });
    expect(expressionToRows("True")).toEqual({ mode: "raw", expression: "True" });
    expect(expressionToRows("a == 1 or b == 2")).toEqual({
      mode: "raw",
      expression: "a == 1 or b == 2",
    });
  });

  it("falls back to raw mode if any one fragment in an AND-chain is unparseable", () => {
    const expr = '(steps.a.output.status_code == 200) and (weird[0] > 1)';
    expect(expressionToRows(expr)).toEqual({ mode: "raw", expression: expr });
  });
});
