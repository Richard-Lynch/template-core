"""Test machinery every integration module shares: its contract suite's base and live tests.

managed by template-core: ``make update`` improves it in every app, so don't edit it here.
"""

from typing import ClassVar

import pytest
from pydantic import ValidationError
from pydantic_settings import BaseSettings


class ContractSuite:
    """The base of a port's contract suite: what every implementation of the port must do.

    A suite (``tests/modules/<name>/contract.py``) subclasses it with async ``test_*`` methods
    that take a ``port`` fixture. Every implementation, the fake included, runs the suite by
    subclassing it in ``test_contract.py`` as a ``Test*`` class with ``implementation`` (the class
    under test, checked against what ``port`` returns) and the ``port`` fixture, set up as the
    suite's docstring says.
    """

    pytestmark: ClassVar[list[pytest.MarkDecorator]] = [pytest.mark.anyio]
    implementation: ClassVar[type]

    @pytest.fixture(autouse=True)
    def runs_the_implementation(self, port: object) -> None:
        """Each test runs against ``implementation``, as the class says (and a check can see)."""
        assert isinstance(port, self.implementation), (
            f"the port fixture returned a {type(port).__name__}, "
            f"not the {self.implementation.__name__} this class names"
        )


def live[S: BaseSettings](settings: type[S]) -> S:
    """``settings`` read from the environment, or skip the test, naming what to set.

    For ``@pytest.mark.live`` tests (``make test-live``): a missing credential is a skip that says
    which variable to set, never a pass, and never a fallback to a fake.

    Args:
        settings: The integration's settings class (its fields read from ``<PREFIX>_<FIELD>``).

    Returns:
        The settings, every required field set.

    Raises:
        ValidationError: A variable is set but invalid (a missing one skips).
    """
    try:
        return settings()
    except ValidationError as error:
        prefix = settings.model_config.get("env_prefix") or ""
        missing = sorted(
            f"{prefix}{issue['loc'][0]}".upper()
            for issue in error.errors()
            if issue["type"] == "missing"
        )
        if len(missing) < len(error.errors()):
            raise
        pytest.skip(f"live: set {', '.join(missing)} to run it")
