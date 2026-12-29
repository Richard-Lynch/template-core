"""The make signal assertion accepts only its known process-group race."""

import signal

import pytest

from tests.kit.signals import assert_make_signalled


@pytest.mark.parametrize(
    ("code", "output", "group", "accepted"),
    [
        (-signal.SIGTERM, "", True, True),
        (2, "make: *** wait: No child processes.  Stop.\n", True, True),
        (2, "make: *** another failure.\n", True, False),
        (1, "make: *** wait: No child processes.  Stop.\n", True, False),
        (2, "make: *** wait: No child processes.  Stop.\n", False, False),
        (-signal.SIGTERM, "", False, True),
        (2, "child: wait: No child processes\n", True, False),
        (2, "make[1]: *** wait: No child processes.  Stop.\n", True, False),
    ],
)
def test_make_signal_assertion(code: int, output: str, group: bool, accepted: bool) -> None:
    if accepted:
        assert_make_signalled(code, signal.SIGTERM, output, group=group)
    else:
        with pytest.raises(AssertionError):
            assert_make_signalled(code, signal.SIGTERM, output, group=group)
