"""Unit tests for app/engine/expressions.py -- pure, no DB. Covers the
built-in modules decision (Prompts/13-builtin-modules.md) and the
regression where simpleeval's own module-object guard silently broke all
five of them (reproduced live: a `json.dumps(steps)` script step failed
every run with "Sorry, modules are not allowed" -- ModuleWrapper fixes
it, see app/engine/expressions.py)."""

from app.engine.expressions import ExpressionError, evaluate_expression


def test_steps_context_accessible():
    result = evaluate_expression(
        'steps["fetch"]["output"]["status_code"]', {"fetch": {"output": {"status_code": 200}}}
    )
    assert result == 200


def test_len_builtin_function():
    assert evaluate_expression("len(steps)", {"a": 1, "b": 2}) == 2


def test_json_module_dumps_and_loads():
    # The exact expression that failed live before ModuleWrapper.
    dumped = evaluate_expression("json.dumps(steps)", {"a": {"output": 1}})
    assert dumped == '{"a": {"output": 1}}'
    assert evaluate_expression('json.loads("[1, 2, 3]")', {}) == [1, 2, 3]


def test_math_module():
    assert evaluate_expression("math.floor(3.7)", {}) == 3
    assert evaluate_expression("math.ceil(3.1)", {}) == 4


def test_re_module():
    assert evaluate_expression('re.match(r"^abc", "abcdef") is not None', {}) is True


def test_random_module():
    # Deterministic via a zero-width range -- proves the module call itself
    # works without asserting on actual randomness.
    assert evaluate_expression("random.randint(5, 5)", {}) == 5


def test_datetime_module():
    result = evaluate_expression("datetime.date(2026, 1, 1).isoformat()", {})
    assert result == "2026-01-01"


def test_private_attribute_still_blocked():
    """ModuleWrapper's own guard -- private/dunder access must still be
    rejected, same as before this fix (only the previously-broken public
    method calls are what changed)."""
    import pytest

    with pytest.raises(ExpressionError):
        evaluate_expression("json.__class__", {})
