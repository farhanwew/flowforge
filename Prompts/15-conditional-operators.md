# Plan: More Conditional Operators for Body JSON

## Current state

Conditional step sudah punya 8 operator via `condition-builder.ts`:

| Operator | Expression |
|----------|-----------|
| contains | `"val" in ref` |
| does not contain | `"val" not in ref` |
| starts with | `ref.startswith("val")` |
| ends with | `ref.endswith("val")` |
| is | `ref == val` |
| is not | `ref != val` |
| is empty | `ref == ""` |
| is not empty | `ref != ""` |

UI: structured row editor (Select field + Select operator + Input value), compile ke `expression` string.

## Yang kurang (untuk body JSON real-world)

| Use case | Operator | Contoh |
|----------|----------|--------|
| Cek count > 0 | `>` | `steps.fetch.output.body.count > 0` |
| Cek price < 100 | `<` | `steps.fetch.output.body.price < 100` |
| Boolean flag | is true/false | `steps.fetch.output.body.active == True` |
| Field exists | is not null | `steps.fetch.output.body.email is not None` |
| Field missing | is null | `steps.fetch.output.body.email is None` |
| Array punya item | has items | `len(steps.fetch.output.body.items) > 0` |
| Array kosong | has no items | `len(steps.fetch.output.body.items) == 0` |

## Changes

### 1 file: `web/src/lib/condition-builder.ts`

#### ConditionOperator type — tambah 8 varian baru
```ts
export type ConditionOperator =
  | "contains" | "not_contains"
  | "starts_with" | "ends_with"
  | "is" | "is_not"
  | "is_empty" | "is_not_empty"
  | "greater_than" | "less_than"           // NEW
  | "is_true" | "is_false"                 // NEW
  | "is_null" | "is_not_null"              // NEW
  | "has_items" | "has_no_items";          // NEW
```

#### OPERATOR_LABELS — tambah label display
```ts
  greater_than: "> (greater than)",
  less_than: "< (less than)",
  is_true: "is true",
  is_false: "is false",
  is_null: "is null",
  is_not_null: "is not null",
  has_items: "has items (len > 0)",
  has_no_items: "has no items (len == 0)",
```

#### VALUELESS_OPERATORS — 6 operator baru tanpa input value
```ts
"is_true", "is_false", "is_null", "is_not_null",
"has_items", "has_no_items"
```

#### rowToExpression — compile ke string
```ts
case "greater_than":  return `(${ref} > ${formatLiteral(row.value)})`;
case "less_than":     return `(${ref} < ${formatLiteral(row.value)})`;
case "is_true":       return `(${ref} == True)`;
case "is_false":      return `(${ref} == False)`;
case "is_null":       return `(${ref} is None)`;
case "is_not_null":   return `(${ref} is not None)`;
case "has_items":     return `(len(${ref}) > 0)`;
case "has_no_items":  return `(len(${ref}) == 0)`;
```

#### ROW_PATTERNS — reverse parse dari string ke rows
```ts
{ operator: "greater_than",  re: /(${REF}) > (.+)/,   order: "ref-value" },
{ operator: "less_than",     re: /(${REF}) < (.+)/,   order: "ref-value" },
{ operator: "is_true",       re: /(${REF}) == True/,  order: "ref-only" },
{ operator: "is_false",      re: /(${REF}) == False/, order: "ref-only" },
{ operator: "is_null",       re: /(${REF}) is None/,  order: "ref-only" },
{ operator: "is_not_null",   re: /(${REF}) is not None/, order: "ref-only" },
{ operator: "has_items",     re: /len\((${REF})\) > 0/,  order: "ref-only" },
{ operator: "has_no_items",  re: /len\((${REF})\) == 0/, order: "ref-only" },
```

### Test file: `web/src/lib/condition-builder.test.ts`

Perlu ada? Cek dulu — kalau belum ada test, tulis test untuk operator baru.

## Tidak berubah

- Backend (expression tetap string, simpleeval support semua operator di atas)
- StepConfigSheet (render dari `OPERATOR_LABELS` otomatis include operator baru)
- Reference helper (tetap generate `steps.{id}.output.{field}` dari ancestor)

## Estimasi

~15 menit, 1 file + 1 test file.
