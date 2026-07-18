# Plan: Built-in Python Modules for Script Execution

## Goal

Script step saat ini hanya punya akses ke `steps` context dan pure expression. User tidak bisa pakai JSON parsing, datetime, math, regex, atau modul Python standar lainnya. Padahal ini sangat berguna untuk workflow data transformation.

## Changes

### 1. `backend/app/engine/expressions.py` — preload modul

```python
# Tambah import
import json, datetime, math, re, random

# Di evaluate_expression, ganti names dict:
evaluator = EvalWithCompoundTypes(names={
    "steps": context,
    "json": json,
    "datetime": datetime,
    "math": math,
    "re": re,
    "random": random,
})
```

### 2. `web/src/components/StepConfigSheet.tsx` — hint di Script form

Tambahin di bawah textarea expression:

```tsx
<p className="text-[10px] text-muted-foreground">
  Built-in: json, datetime, math, re, random — no import needed, just use directly
  (e.g. json.dumps(...), datetime.now(), math.ceil(...), re.search(...), random.randint(...))
</p>
```

## Example usage setelah perubahan

```python
# JSON manipulation
json.dumps({"status": "ok", "count": len(steps["fetch"]["output"]["body"])})

# Datetime
datetime.now().isoformat()
datetime.now().strftime("%Y-%m-%d %H:%M")

# Math
math.ceil(steps["calc"]["output"]["value"])
math.floor(price * 1.1)  # tax calculation

# Regex
re.search(r"\d+", steps["html"]["output"]["body"]).group()

# Random (untuk test/dev)
random.randint(1, 100)
```

## Security

Semua modul ini **read-only / pure computation** — tidak ada file I/O, network, atau subprocess:
- `json` — encode/decode string (memory only)
- `datetime` — time computation
- `math` — arithmetic functions
- `re` — regex matching (memory only)
- `random` — random number generation

Tidak ada peningkatan attack surface dibandingkan expression evaluation saat ini.

## Files to change

| File | Perubahan |
|------|-----------|
| `backend/app/engine/expressions.py` | Tambah import + 5 names ke evaluator |
| `web/src/components/StepConfigSheet.tsx` | Hint text di Script form |

## Estimasi

~10 menit, 2 file.
