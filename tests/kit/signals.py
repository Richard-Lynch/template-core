"""Assertions for processes stopped by signals."""

import re


def assert_make_signalled(code: int, signum: int, output: str, *, group: bool) -> None:
    """Check make's exit after a signal, including its process-group wait race.

    A signal to the group reaches make and its child together. On a busy machine the child can
    end before make runs again; make's wait then returns it. Make's own handler runs before make
    has noted that, waits for the child once more, finds no child, and exits 2 with that message.
    This order is inferred from the message and from slowing only make. The child has ended by
    then, so its output is complete; callers still check that nothing is left.

    https://github.com/Richard-Lynch/template-core/issues/526
    """
    make_wait = re.search(r"(?m)^make: \*\*\* wait: No child processes\b", output)
    assert code == -signum or (group and code == 2 and make_wait), (code, output)
