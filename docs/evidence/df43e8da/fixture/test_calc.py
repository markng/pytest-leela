import pytest
from calc import increase, double, positive


def describe_calculator():
    def describe_nested():
        @pytest.mark.parametrize("value", range(6))
        def it_increases(value):
            assert increase(value) == value + 1

        @pytest.mark.parametrize("value", range(6))
        def it_doubles(value):
            assert double(value) == value * 2

        @pytest.mark.parametrize("value", [-2, -1, 0, 1, 2])
        def it_checks_sign(value):
            assert positive(value) is (value > 0)
