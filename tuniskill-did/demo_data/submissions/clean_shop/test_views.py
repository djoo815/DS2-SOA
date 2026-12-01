import pytest

from .views import apply_discount


@pytest.mark.parametrize("total,loyal,expected", [(200, True, 180.0), (50, True, 50), (200, False, 200)])
def test_apply_discount(total, loyal, expected):
    assert apply_discount(total, loyal) == expected
