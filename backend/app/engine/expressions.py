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

from simpleeval import EvalWithCompoundTypes, InvalidExpression


class ExpressionError(Exception):
    """Raised when an expression fails to evaluate — bad syntax, disallowed
    operation, or a runtime error inside the expression itself."""


def evaluate_expression(expression: str, context: dict) -> object:
    """`context` is prior steps' outputs, keyed by step id — e.g.
    `steps.fetch.output.status_code > 200`. Any exception from simpleeval
    (syntax, disallowed function, etc.) is normalized to ExpressionError so
    callers don't need to know simpleeval's exception hierarchy."""
    evaluator = EvalWithCompoundTypes(names={
        "steps": context,
        "json": _json,
        "datetime": _datetime,
        "math": _math,
        "re": _re,
        "random": _random,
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
