"""How long each step of an end-to-end test took, so slow growth shows in every CI log."""

import time
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass, field


@dataclass
class Steps:
    """The steps timed since the last report, in order."""

    taken: list[tuple[str, float]] = field(default_factory=list)

    @contextmanager
    def step(self, name: str) -> Generator[None]:
        """Time the block; one that raises counts too (a slow failure is still slow)."""
        begin = time.monotonic()
        try:
            yield
        finally:
            self.taken.append((name, time.monotonic() - begin))

    def report(self, title: str) -> str:
        """A line per step, then forget them: the next test starts afresh."""
        total = sum(seconds for _, seconds in self.taken)
        lines = [f"{title}: {total:.0f}s in {len(self.taken)} steps"]
        lines += [f"  {seconds:6.1f}s  {name}" for name, seconds in self.taken]
        self.taken.clear()
        return "\n".join(lines)


STEPS = Steps()
