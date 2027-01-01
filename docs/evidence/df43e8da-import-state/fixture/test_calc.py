import pytest
from calc import increase as _increase


def describe_outer():
    def describe_nested():
        @pytest.mark.parametrize("value", [1, 2])
        def it_increases(value):
            import importlib_metadata

            assert importlib_metadata.version("pytest-describe")
            assert _increase(value) == value + 1
