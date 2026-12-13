"""KPI formulas: a tiny arithmetic language, parsed once and evaluated with Decimal.

Formulas are written as in the registry (``clicks / impressions * 100``) and may use input
names, whole-number constants, ``+ - * /``, unary minus and parentheses. Nothing else is
accepted, so a registry file can never run code. Evaluation never invents values: a missing
input or a zero denominator makes the whole result unavailable, with the reason.
"""

import ast
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal, cast

Dimension = Literal["money", "number"]


class FormulaError(ValueError):
    """The formula text is not valid (raised when the registry loads)."""


class Unavailable(Exception):  # noqa: N818 (a result, not a failure)
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class Formula:
    text: str
    tree: ast.expr
    inputs: frozenset[str]

    def evaluate(self, values: dict[str, Decimal | None]) -> Decimal:
        """Inputs are already in base units (money in minor units). ``None`` = missing."""
        return _eval(self.tree, values, self.text)

    def dimension(self, inputs: dict[str, Dimension]) -> Dimension:
        return _dimension(self.tree, inputs, self.text)


_ALLOWED_OPS = (ast.Add, ast.Sub, ast.Mult, ast.Div)


def parse(text: str) -> Formula:
    try:
        tree = ast.parse(text, mode="eval").body
    except SyntaxError as exc:
        raise FormulaError(f"cannot parse formula {text!r}") from exc
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.BinOp):
            if not isinstance(node.op, _ALLOWED_OPS):
                raise FormulaError(f"only + - * / are allowed in {text!r}")
        elif isinstance(node, ast.UnaryOp):
            if not isinstance(node.op, ast.USub):
                raise FormulaError(f"only unary minus is allowed in {text!r}")
        elif isinstance(node, ast.Name):
            names.add(node.id)
        elif isinstance(node, ast.Constant):
            if type(node.value) is not int:
                raise FormulaError(f"constants must be whole numbers in {text!r}")
        elif not isinstance(node, ast.operator | ast.unaryop | ast.expr_context):
            raise FormulaError(f"{type(node).__name__} is not allowed in {text!r}")
    return Formula(text=text, tree=tree, inputs=frozenset(names))


def _eval(node: ast.expr, values: dict[str, Decimal | None], text: str) -> Decimal:
    if isinstance(node, ast.Constant):
        return Decimal(cast(int, node.value))  # parse() admits only int constants
    if isinstance(node, ast.Name):
        value = values.get(node.id)
        if value is None:
            raise Unavailable(f"missing input: {node.id}")
        return value
    if isinstance(node, ast.UnaryOp):
        return -_eval(node.operand, values, text)
    if isinstance(node, ast.BinOp):
        left = _eval(node.left, values, text)
        right = _eval(node.right, values, text)
        if isinstance(node.op, ast.Add):
            return left + right
        if isinstance(node.op, ast.Sub):
            return left - right
        if isinstance(node.op, ast.Mult):
            return left * right
        if right == 0:
            raise Unavailable(f"zero denominator: {ast.unparse(node.right)}")
        return left / right
    raise FormulaError(f"unexpected node in {text!r}")  # pragma: no cover (parse rejects it)


def _dimension(node: ast.expr, inputs: dict[str, Dimension], text: str) -> Dimension:
    """Money may be added to money, scaled, or divided; a number divided by money is
    meaningless and refused, so a formula cannot silently produce the wrong unit."""
    if isinstance(node, ast.Constant):
        return "number"
    if isinstance(node, ast.Name):
        if node.id not in inputs:
            raise FormulaError(f"{node.id!r} is not a declared input of {text!r}")
        return inputs[node.id]
    if isinstance(node, ast.UnaryOp):
        return _dimension(node.operand, inputs, text)
    if isinstance(node, ast.BinOp):
        left = _dimension(node.left, inputs, text)
        right = _dimension(node.right, inputs, text)
        if isinstance(node.op, ast.Add | ast.Sub):
            if left != right:
                raise FormulaError(f"cannot add or subtract money and numbers in {text!r}")
            return left
        if isinstance(node.op, ast.Mult):
            if left == right == "money":
                raise FormulaError(f"cannot multiply money by money in {text!r}")
            return "money" if "money" in (left, right) else "number"
        if left == "money":
            return "number" if right == "money" else "money"
        if right == "money":
            raise FormulaError(f"cannot divide a number by money in {text!r}")
        return "number"
    raise FormulaError(f"unexpected node in {text!r}")  # pragma: no cover
