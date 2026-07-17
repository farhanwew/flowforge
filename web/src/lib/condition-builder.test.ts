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

  it("compiles contains/not_contains as 'VALUE in REF'", () => {
    expect(rowsToExpression([
      { reference: "steps.a.output.body", operator: "contains", value: "hello" },
    ])).toBe('("hello" in steps.a.output.body)');
  });

  it("compiles starts_with/ends_with as method calls", () => {
    expect(rowsToExpression([
      { reference: "steps.a.output.body", operator: "starts_with", value: "prefix" },
    ])).toBe('(steps.a.output.body.startswith("prefix"))');
  });

  it("compiles is_empty/is_not_empty ignoring the value field", () => {
    expect(rowsToExpression([
      { reference: "steps.a.output.body", operator: "is_empty", value: "ignored" },
    ])).toBe('(steps.a.output.body == "")');
  });

  it("compiles greater_than/less_than", () => {
    expect(rowsToExpression([
      { reference: "steps.a.output.count", operator: "greater_than", value: "0" },
    ])).toBe("(steps.a.output.count > 0)");
    expect(rowsToExpression([
      { reference: "steps.a.output.price", operator: "less_than", value: "100" },
    ])).toBe("(steps.a.output.price < 100)");
  });

  it("compiles is_true/is_false", () => {
    expect(rowsToExpression([
      { reference: "steps.a.output.active", operator: "is_true", value: "" },
    ])).toBe("(steps.a.output.active == True)");
    expect(rowsToExpression([
      { reference: "steps.a.output.disabled", operator: "is_false", value: "" },
    ])).toBe("(steps.a.output.disabled == False)");
  });

  it("compiles is_null/is_not_null", () => {
    expect(rowsToExpression([
      { reference: "steps.a.output.email", operator: "is_null", value: "" },
    ])).toBe("(steps.a.output.email is None)");
    expect(rowsToExpression([
      { reference: "steps.a.output.email", operator: "is_not_null", value: "" },
    ])).toBe("(steps.a.output.email is not None)");
  });

  it("compiles has_items/has_no_items", () => {
    expect(rowsToExpression([
      { reference: "steps.a.output.items", operator: "has_items", value: "" },
    ])).toBe("(len(steps.a.output.items) > 0)");
    expect(rowsToExpression([
      { reference: "steps.a.output.items", operator: "has_no_items", value: "" },
    ])).toBe("(len(steps.a.output.items) == 0)");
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

  it("AND-joins new operators", () => {
    const rows: ConditionRow[] = [
      { reference: "steps.a.output.status_code", operator: "greater_than", value: "199" },
      { reference: "steps.a.output.active", operator: "is_true", value: "" },
      { reference: "steps.a.output.items", operator: "has_items", value: "" },
    ];
    expect(rowsToExpression(rows)).toBe(
      "(steps.a.output.status_code > 199) and (steps.a.output.active == True) and (len(steps.a.output.items) > 0)",
    );
  });
});

describe("expressionToRows", () => {
  it("round-trips a single row", () => {
    const rows: ConditionRow[] = [
      { reference: "steps.a.output.status_code", operator: "is", value: "200" },
    ];
    expect(expressionToRows(rowsToExpression(rows))).toEqual({ mode: "rows", rows });
  });

  it("round-trips new operators", () => {
    const rows: ConditionRow[] = [
      { reference: "steps.a.output.count", operator: "greater_than", value: "0" },
      { reference: "steps.a.output.active", operator: "is_true", value: "" },
      { reference: "steps.a.output.email", operator: "is_null", value: "" },
      { reference: "steps.a.output.items", operator: "has_items", value: "" },
    ];
    expect(expressionToRows(rowsToExpression(rows))).toEqual({ mode: "rows", rows });
  });

  it("returns empty rows for an empty expression", () => {
    expect(expressionToRows("")).toEqual({ mode: "rows", rows: [] });
  });

  it("falls back to raw mode for unparseable expressions", () => {
    expect(expressionToRows("True")).toEqual({ mode: "raw", expression: "True" });
    expect(expressionToRows("a == 1 or b == 2")).toEqual({
      mode: "raw",
      expression: "a == 1 or b == 2",
    });
  });

  it("parses bare greater_than/less_than as structured rows", () => {
    expect(expressionToRows("count > 10")).toEqual({
      mode: "rows",
      rows: [{ reference: "count", operator: "greater_than", value: "10" }],
    });
    expect(expressionToRows("price < 100")).toEqual({
      mode: "rows",
      rows: [{ reference: "price", operator: "less_than", value: "100" }],
    });
  });
});
