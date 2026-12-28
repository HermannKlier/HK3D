# -*- coding: utf-8 -*-
"""Evaluador seguro de expresiones de parámetros (S8).

Evalúa expresiones del documento sobre `Document.parameters` con `ast`, sin
`eval`/`exec`: solo nombres de parámetros, las funciones `min`, `max`,
`sqrt`, `sin`, `cos`, `tan`, `abs` y los operadores `+ - * /` y `**`
con paréntesis. Los ángulos de `sin`/`cos`/`tan` van en grados, porque la
unidad interna de ángulo es `deg` (ver hk3d/core/units.py).

Depende de: hk3d/core/errors.py (ExpressionError, ParameterCycle) y stdlib
(`ast`, `math`). Nombre desconocido, atributo, llamada no permitida o texto no
expresable -> `ExpressionError` nombrando el identificador; autorreferencia
directa o indirecta -> `ParameterCycle`.
"""

import ast
import math

from .errors import ExpressionError, ParameterCycle


def _sin_deg(x):
    return math.sin(math.radians(x))


def _cos_deg(x):
    return math.cos(math.radians(x))


def _tan_deg(x):
    return math.tan(math.radians(x))


# nombre -> (función, mínimo de argumentos, máximo de argumentos o None)
_FUNCTIONS = {
    "min": (min, 1, None),
    "max": (max, 1, None),
    "sqrt": (math.sqrt, 1, 1),
    "abs": (abs, 1, 1),
    "sin": (_sin_deg, 1, 1),
    "cos": (_cos_deg, 1, 1),
    "tan": (_tan_deg, 1, 1),
}

ALLOWED_FUNCTIONS = tuple(sorted(_FUNCTIONS))

_BIN_OPS = (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Pow)


def evaluate(expression, parameters=None):
    """Evalúa `expression` (`str` o número) con los parámetros dados y devuelve float.

    Los parámetros pueden ser números o expresiones `str`; se resuelven de forma
    recursiva con detección de ciclos.
    """
    params = dict(parameters or {})
    return _evaluate(expression, params, ())


def evaluate_parameters(parameters):
    """Evalúa todos los valores de `parameters` y devuelve {nombre: float} en orden."""
    params = dict(parameters or {})
    out = {}
    for name in params:
        out[name] = _evaluate(params[name], params, (name,))
    return out


def _evaluate(expression, params, stack):
    if isinstance(expression, bool):
        raise ExpressionError("expresión inválida (bool): %r" % (expression,))
    if isinstance(expression, (int, float)):
        return float(expression)
    if not isinstance(expression, str):
        raise ExpressionError("expresión no expresable: %r" % (expression,))
    text = expression.strip()
    if not text:
        raise ExpressionError("expresión vacía")
    try:
        tree = ast.parse(text, mode="eval")
    except SyntaxError:
        raise ExpressionError("expresión no expresable: %s" % text)
    return _eval_node(tree.body, text, params, stack)


def _eval_node(node, text, params, stack):
    if isinstance(node, ast.Constant):
        value = node.value
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ExpressionError("constante no permitida en '%s': %r" % (text, value))
        return float(value)

    if isinstance(node, ast.Name):
        name = node.id
        if name not in params:
            raise ExpressionError("nombre desconocido en '%s': %s" % (text, name))
        if name in stack:
            raise ParameterCycle("ciclo de parámetros: %s" % " -> ".join(stack + (name,)))
        return _evaluate(params[name], params, stack + (name,))

    if isinstance(node, ast.BinOp):
        if not isinstance(node.op, _BIN_OPS):
            raise ExpressionError("operador no permitido en '%s'" % text)
        left = _eval_node(node.left, text, params, stack)
        right = _eval_node(node.right, text, params, stack)
        try:
            if isinstance(node.op, ast.Add):
                return left + right
            if isinstance(node.op, ast.Sub):
                return left - right
            if isinstance(node.op, ast.Mult):
                return left * right
            if isinstance(node.op, ast.Div):
                if right == 0:
                    raise ExpressionError("división por cero en '%s'" % text)
                return left / right
            result = left ** right
        except ExpressionError:
            raise
        except (OverflowError, ZeroDivisionError, ValueError) as exc:
            raise ExpressionError("evaluación fallida en '%s': %s" % (text, exc))
        if isinstance(result, complex) or not isinstance(result, float):
            raise ExpressionError("resultado no real en '%s'" % text)
        return float(result)

    if isinstance(node, ast.UnaryOp):
        if isinstance(node.op, ast.USub):
            return -_eval_node(node.operand, text, params, stack)
        if isinstance(node.op, ast.UAdd):
            return +_eval_node(node.operand, text, params, stack)
        raise ExpressionError("operador no permitido en '%s'" % text)

    if isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name):
            raise ExpressionError("llamada no permitida en '%s'" % text)
        fname = node.func.id
        if fname not in _FUNCTIONS:
            raise ExpressionError("función no permitida en '%s': %s" % (text, fname))
        if node.keywords:
            raise ExpressionError("argumentos con nombre no permitidos en '%s'" % text)
        func, min_args, max_args = _FUNCTIONS[fname]
        args = [_eval_node(arg, text, params, stack) for arg in node.args]
        if len(args) < min_args or (max_args is not None and len(args) > max_args):
            raise ExpressionError("cantidad de argumentos inválida en '%s': %s" % (text, fname))
        try:
            return float(func(*args))
        except (ValueError, TypeError, OverflowError, ZeroDivisionError) as exc:
            raise ExpressionError("evaluación fallida en '%s': %s" % (text, exc))

    if isinstance(node, ast.Attribute):
        raise ExpressionError("atributo no permitido en '%s': %s" % (text, node.attr))

    raise ExpressionError("expresión no expresable: %s" % text)
