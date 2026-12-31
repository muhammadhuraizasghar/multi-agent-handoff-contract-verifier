"""Safe precondition expression evaluation.

Preconditions are written by contract authors, who are trusted, but a
contract file is still data, not code. Expressions are parsed with the
standard-library AST and walked node by node; only comparisons, boolean
logic, membership tests, literals, and context names are allowed. Attribute
access, subscripts, calls, and arithmetic on names are rejected so a
malicious or mistaken contract can never execute code in the verifier.
"""
from __future__ import annotations

import ast
from typing import Any


class ExpressionError(ValueError):
    """Raised when a precondition cannot be evaluated safely."""


_COMPARISONS = {
    ast.Eq: lambda a, b: a == b,
    ast.NotEq: lambda a, b: a != b,
    ast.Lt: lambda a, b: a < b,
    ast.LtE: lambda a, b: a <= b,
    ast.Gt: lambda a, b: a > b,
    ast.GtE: lambda a, b: a >= b,
    ast.In: lambda a, b: a in b,
    ast.NotIn: lambda a, b: a not in b,
}


def evaluate(expression: str, context: dict[str, Any]) -> bool:
    """Evaluate ``expression`` against ``context``.

    ``true``/``false``/``null`` are accepted as aliases for the Python
    literals so contracts written in JSON style work unchanged.
    """
    # A contract is JSON data, so a precondition can arrive as a number or
    # null, and a hostile or generated contract can nest "not" thousands of
    # times. Both must surface as an unevaluable precondition, not crash
    # the verifier with TypeError or RecursionError.
    if not isinstance(expression, str) or not expression.strip():
        raise ExpressionError("precondition expression must be a non-empty string")
    try:
        tree = ast.parse(expression, mode="eval")
        return bool(_eval_node(tree.body, context))
    except SyntaxError as exc:
        raise ExpressionError(f"invalid expression: {exc.msg}") from exc
    except (ValueError, RecursionError) as exc:
        raise ExpressionError(f"invalid expression: {exc}") from exc


def _eval_node(node: ast.AST, context: dict[str, Any]) -> Any:
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Name):
        aliases = {"true": True, "false": False, "null": None}
        if node.id in aliases:
            return aliases[node.id]
        if node.id not in context:
            raise ExpressionError(f"unknown name: {node.id}")
        return context[node.id]
    if isinstance(node, (ast.List, ast.Tuple)):
        return [_eval_node(elt, context) for elt in node.elts]
    if isinstance(node, ast.BoolOp):
        # Short-circuit like Python: "ready or fallback_name" must not raise
        # on the right side when the left side already decides the result.
        # Eager evaluation made such preconditions unevaluable instead of
        # satisfied, rejecting handoffs the contract meant to accept.
        if isinstance(node.op, ast.And):
            return all(_eval_node(v, context) for v in node.values)
        if isinstance(node.op, ast.Or):
            return any(_eval_node(v, context) for v in node.values)
        raise ExpressionError("unsupported boolean operator")
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        return not _eval_node(node.operand, context)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        value = _eval_node(node.operand, context)
        if not isinstance(value, (int, float)) or isinstance(value, bool):
            raise ExpressionError("unary sign applies to numbers only")
        return -value if isinstance(node.op, ast.USub) else value
    if isinstance(node, ast.Compare):
        left = _eval_node(node.left, context)
        for op, comparator in zip(node.ops, node.comparators):
            right = _eval_node(comparator, context)
            fn = _COMPARISONS.get(type(op))
            if fn is None:
                raise ExpressionError(f"unsupported comparison: {type(op).__name__}")
            try:
                if not fn(left, right):
                    return False
            except TypeError as exc:
                raise ExpressionError(f"comparison failed: {exc}") from exc
            left = right
        return True
    raise ExpressionError(f"unsupported syntax: {type(node).__name__}")
