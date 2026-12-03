"""AST-whitelisted safe math expression parser/evaluator (never uses eval/exec)."""

import ast
import math
from .errors import DiagramSpecError

_ALLOWED_FUNCS = {
    "sin": math.sin,
    "cos": math.cos,
    "tan": math.tan,
    "sqrt": math.sqrt,
    "log": math.log,
    "exp": math.exp,
    "abs": abs,
}

_ALLOWED_CONSTS = {
    "pi": math.pi,
    "e": math.e,
}

_MAX_NODES = 64
_MAX_EXPR_LEN = 200
_MAX_EXPONENT = 50.0


def _validate_ast(node, count=0):
    count += 1
    if count > _MAX_NODES:
        raise DiagramSpecError("expression exceeds maximum AST node limit")

    if isinstance(node, ast.Expression):
        return _validate_ast(node.body, count)

    if isinstance(node, ast.Constant):
        if isinstance(node.value, bool) or not isinstance(node.value, (int, float)):
            raise DiagramSpecError("only numeric constants are allowed in expressions")
        return count

    if isinstance(node, ast.Name):
        if node.id != "x" and node.id not in _ALLOWED_CONSTS:
            raise DiagramSpecError(f"unknown identifier in expression: {node.id!r}")
        return count

    if isinstance(node, ast.UnaryOp):
        if not isinstance(node.op, (ast.UAdd, ast.USub)):
            raise DiagramSpecError("unsupported unary operator in expression")
        return _validate_ast(node.operand, count)

    if isinstance(node, ast.BinOp):
        if not isinstance(node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Pow)):
            raise DiagramSpecError("unsupported binary operator in expression")
        count = _validate_ast(node.left, count)
        return _validate_ast(node.right, count)

    if isinstance(node, ast.Call):
        if node.keywords:
            raise DiagramSpecError("keyword arguments are not allowed in expressions")
        if not isinstance(node.func, ast.Name) or node.func.id not in _ALLOWED_FUNCS:
            func_name = getattr(node.func, "id", type(node.func).__name__)
            raise DiagramSpecError(f"function {func_name!r} is not allowed in expressions")
        if len(node.args) != 1:
            raise DiagramSpecError(f"function {node.func.id!r} expects exactly 1 argument")
        return _validate_ast(node.args[0], count)

    raise DiagramSpecError(f"disallowed syntax {type(node).__name__} in expression")


def compile_safe_expr(expr: str) -> ast.Expression:
    """Parse and validate a math expression string in x; raises DiagramSpecError if unsafe."""
    if not isinstance(expr, str) or not expr.strip():
        raise DiagramSpecError("expression must be a non-empty string")
    if len(expr) > _MAX_EXPR_LEN:
        raise DiagramSpecError(f"expression exceeds {_MAX_EXPR_LEN} characters")
    try:
        tree = ast.parse(expr.strip(), mode="eval")
    except SyntaxError as exc:
        raise DiagramSpecError(f"invalid math expression {expr!r}: {exc.msg}") from exc
    _validate_ast(tree)
    return tree


def _eval_node(node, x_val: float) -> float:
    if isinstance(node, ast.Expression):
        return _eval_node(node.body, x_val)
    if isinstance(node, ast.Constant):
        return float(node.value)
    if isinstance(node, ast.Name):
        if node.id == "x":
            return float(x_val)
        return float(_ALLOWED_CONSTS[node.id])
    if isinstance(node, ast.UnaryOp):
        v = _eval_node(node.operand, x_val)
        return +v if isinstance(node.op, ast.UAdd) else -v
    if isinstance(node, ast.BinOp):
        left = _eval_node(node.left, x_val)
        right = _eval_node(node.right, x_val)
        if isinstance(node.op, ast.Add):
            return left + right
        if isinstance(node.op, ast.Sub):
            return left - right
        if isinstance(node.op, ast.Mult):
            return left * right
        if isinstance(node.op, ast.Div):
            return left / right
        if isinstance(node.op, ast.Pow):
            if abs(right) > _MAX_EXPONENT:
                raise OverflowError("exponent magnitude exceeds limit")
            if left < 0 and not float(right).is_integer():
                raise ValueError("fractional power of negative number")
            return left ** right
    if isinstance(node, ast.Call):
        arg = _eval_node(node.args[0], x_val)
        return float(_ALLOWED_FUNCS[node.func.id](arg))
    raise DiagramSpecError(f"disallowed AST node {type(node).__name__}")


def eval_safe_expr(expr_or_tree, x_val: float) -> float:
    """Evaluate a validated AST or expression string at scalar x_val."""
    tree = expr_or_tree if isinstance(expr_or_tree, ast.Expression) else compile_safe_expr(expr_or_tree)
    res = _eval_node(tree, x_val)
    if isinstance(res, complex) or not math.isfinite(res):
        raise ValueError("non-finite result")
    return float(res)
