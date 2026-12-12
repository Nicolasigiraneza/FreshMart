
import pytest

from backend.app import positive_integer


def test_accepts_positive_integer():
    assert positive_integer(10, "Quantity") == 10


def test_accepts_numeric_string():
    assert positive_integer("25", "Quantity") == 25


def test_accepts_zero_when_allowed():
    assert positive_integer(0, "Stock", allow_zero=True) == 0


def test_rejects_zero_when_not_allowed():
    with pytest.raises(ValueError, match="greater than zero"):
        positive_integer(0, "Quantity")


def test_rejects_negative_integer():
    with pytest.raises(ValueError, match="greater than zero"):
        positive_integer(-5, "Quantity")


def test_rejects_text():
    with pytest.raises(ValueError, match="whole number"):
        positive_integer("abc", "Quantity")


def test_rejects_decimal_quantity():
    with pytest.raises(ValueError, match="whole number"):
        positive_integer("2.5", "Quantity")


def test_rejects_negative_stock_when_zero_allowed():
    with pytest.raises(ValueError, match="zero or greater"):
        positive_integer(-3, "Stock", allow_zero=True)
