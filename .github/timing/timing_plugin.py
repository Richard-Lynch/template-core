"""Timing experiment for issue 610, never merged: what each test and each shared step costs.

Loaded with `-p timing_plugin`. Each xdist worker writes one JSON file into $TIMING_OUT.
"""

import json
import os
import resource
import subprocess
import time
from collections import defaultdict
from pathlib import Path

import copier
import pytest

TESTS: dict[str, dict[str, float]] = {}
KINDS: dict[str, list[float]] = defaultdict(lambda: [0, 0.0])
FIXTURES: dict[str, list[float]] = defaultdict(lambda: [0, 0.0])
BEGAN = time.time()


def cpu() -> tuple[float, float]:
    own = resource.getrusage(resource.RUSAGE_SELF)
    kids = resource.getrusage(resource.RUSAGE_CHILDREN)
    return own.ru_utime + own.ru_stime, kids.ru_utime + kids.ru_stime


def timed(kind: str, call):
    def wrapped(*args, **kwargs):
        begin = time.monotonic()
        try:
            return call(*args, **kwargs)
        finally:
            KINDS[kind][0] += 1
            KINDS[kind][1] += time.monotonic() - begin

    return wrapped


copier.run_copy = timed("copier.run_copy", copier.run_copy)
copier.run_update = timed("copier.run_update", copier.run_update)
_run = subprocess.run


def run(*args, **kwargs):
    argv = args[0] if args else kwargs.get("args")
    words = [str(a) for a in argv] if isinstance(argv, (list, tuple)) else [str(argv)]
    name = os.path.basename(words[0])
    if name == "git":
        rest = [w for i, w in enumerate(words[1:], 1) if not w.startswith("-") and words[i - 1] != "-c"]
        name = f"git {rest[0] if rest else ''}"
    elif name == "make":
        name = f"make {words[1] if len(words) > 1 else ''}"
    elif name.startswith("python"):
        name = "python " + " ".join(os.path.basename(w) for w in words[1:3])[:50]
    begin = time.monotonic()
    try:
        return _run(*args, **kwargs)
    finally:
        KINDS[f"run {name}"][0] += 1
        KINDS[f"run {name}"][1] += time.monotonic() - begin


subprocess.run = run


@pytest.hookimpl(wrapper=True)
def pytest_fixture_setup(fixturedef, request):
    begin = time.monotonic()
    try:
        return (yield)
    finally:
        name = f"{fixturedef.scope} {fixturedef.baseid.split('/')[-1]}::{fixturedef.argname}"
        FIXTURES[name][0] += 1
        FIXTURES[name][1] += time.monotonic() - begin


@pytest.hookimpl(wrapper=True)
def pytest_runtest_protocol(item):
    begin, (own, kids) = time.time(), cpu()
    try:
        return (yield)
    finally:
        after = cpu()
        TESTS.setdefault(item.nodeid, {}).update(
            start=begin, wall=time.time() - begin, own=after[0] - own, kids=after[1] - kids
        )


def pytest_runtest_logreport(report):
    # On a worker this sees its own tests; on the controller (no worker id) everyone's: not written.
    entry = TESTS.setdefault(report.nodeid, {})
    entry[report.when] = report.duration
    if report.failed:
        entry["failed"] = 1
    if report.skipped:
        entry["skipped"] = 1


def pytest_sessionfinish(session):
    worker = os.environ.get("PYTEST_XDIST_WORKER")
    if worker is None and session.config.getoption("numprocesses", None):
        return
    out = {
        "began": BEGAN,
        "ended": time.time(),
        "tests": TESTS,
        "kinds": KINDS,
        "fixtures": FIXTURES,
    }
    folder = Path(os.environ["TIMING_OUT"])
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{worker or 'main'}.json").write_text(json.dumps(out))
