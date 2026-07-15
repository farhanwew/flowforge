"""Safe expression evaluation for conditional branches and script steps.
Uses simpleeval — a restricted evaluator with no access to imports, file I/O,
or arbitrary attribute access — never Python's built-in eval(). This is the
enforcement point for the "arbitrary code execution is out of scope"
decision in Prompts/02-dag-engine.md."""

from simpleeval import EvalWithCompoundTypes, InvalidExpression


class ExpressionError(Exception):
    """Raised when an expression fails to evaluate — bad syntax, disallowed
    operation, or a runtime error inside the expression itself."""


def evaluate_expression(expression: str, context: dict) -> object:
    """`context` is prior steps' outputs, keyed by step id — e.g.
    `steps.fetch.output.status_code > 200`. Any exception from simpleeval
    (syntax, disallowed function, etc.) is normalized to ExpressionError so
    callers don't need to know simpleeval's exception hierarchy."""
    evaluator = EvalWithCompoundTypes(names={"steps": context})
    try:
        return evaluator.eval(expression)
    except InvalidExpression as e:
        raise ExpressionError(f"invalid expression '{expression}': {e}") from e
    except Exception as e:  # noqa: BLE001 — simpleeval can raise plain Python
        # exceptions (ZeroDivisionError, KeyError, ...) from inside the
        # sandboxed expression; normalize all of them the same way.
        raise ExpressionError(f"error evaluating '{expression}': {e}") from e
