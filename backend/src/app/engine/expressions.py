"""Safe expression evaluation for conditional branches and script steps.
Uses simpleeval -- a restricted evaluator with no access to imports, file I/O,
or arbitrary attribute access -- never Python's built-in eval(). This is the
enforcement point for the "arbitrary code execution is out of scope"
decision in Prompts/02-dag-engine.md.

Built-in modules (json, datetime, math, re, random) are pre-loaded as safe
computation-only utilities -- no file I/O, network, or subprocess access.
See Prompts/13-builtin-modules.md."""

import datetime as _datetime
import json as _json
import math as _math
import random as _random
import re as _re

from simpleeval import EvalWithCompoundTypes, InvalidExpression, ModuleWrapper


class ExpressionError(Exception):
    """Raised when an expression fails to evaluate — bad syntax, disallowed
    operation, or a runtime error inside the expression itself."""


def evaluate_expression(expression: str, context: dict, trigger: dict | None = None) -> object:
    """`context` is prior steps' outputs, keyed by step id — e.g.
    `steps["fetch"]["output"]["status_code"] > 200`. `trigger` is the raw
    JSON body of whatever triggered this run (webhook only, today) --
    deliberately a separate top-level name from `steps`, not nested under
    it, since it isn't a step's output. Defaults to `{}` (not `None`) so
    `trigger["x"]` fails with a normal KeyError-turned-ExpressionError
    instead of an unrelated "NoneType is not subscriptable" on a
    manual/schedule-triggered run that has no payload. See
    Prompts/22-webhook-trigger-payload.md.

    Any exception from simpleeval (syntax, disallowed function, etc.) is
    normalized to ExpressionError so callers don't need to know
    simpleeval's exception hierarchy."""
    # ModuleWrapper, not the raw module -- simpleeval's own
    # _check_disallowed_items rejects any bare `types.ModuleType` value
    # that an expression touches ("Sorry, modules are not allowed"),
    # precisely to stop this kind of "just hand it a whole module" shortcut
    # from becoming a sandbox escape. ModuleWrapper is simpleeval's
    # documented opt-in for exactly this case: attribute access still goes
    # through it (blocking private/dunder names and its own
    # DISALLOW_METHODS list), so `json.dumps(...)` etc. now actually work
    # instead of failing on the module reference itself, whether or not a
    # method is even called on it.
    evaluator = EvalWithCompoundTypes(names={
        "steps": context,
        "trigger": trigger if trigger is not None else {},
        "json": ModuleWrapper(_json),
        "datetime": ModuleWrapper(_datetime),
        "math": ModuleWrapper(_math),
        "re": ModuleWrapper(_re),
        "random": ModuleWrapper(_random),
    })
    evaluator.functions["len"] = len
    try:
        return evaluator.eval(expression)
    except InvalidExpression as e:
        raise ExpressionError(f"invalid expression '{expression}': {e}") from e
    except Exception as e:  # noqa: BLE001 — simpleeval can raise plain Python
        # exceptions (ZeroDivisionError, KeyError, ...) from inside the
        # sandboxed expression; normalize all of them the same way.
        raise ExpressionError(f"error evaluating '{expression}': {e}") from e
