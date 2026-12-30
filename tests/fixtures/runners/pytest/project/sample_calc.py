"""The sample module every runner fixture measures."""


def add(left: int, right: int) -> int:
    """Return the sum."""
    return left + right


def divide(left: int, right: int) -> float:
    """Return the quotient; refuse a zero divisor."""
    if right == 0:
        raise ZeroDivisionError("division by zero")
    return left / right


def unused(value: int) -> int:
    """Stay uncalled, so that no test covers it."""
    return value * 2
