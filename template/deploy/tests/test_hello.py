# Seeded by template-core: an example, yours to replace.
"""The hello play against a scratch directory of this machine: it writes, then changes nothing."""

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

DEPLOY = Path(__file__).resolve().parents[1]


def run(playbook: str, variables: dict[str, str]) -> str:
    argv = ["ansible-playbook", f"playbooks/{playbook}", "-e", json.dumps(variables)]
    env = os.environ | {"ANSIBLE_CONFIG": str(DEPLOY / "ansible.cfg")}
    done = subprocess.run(argv, cwd=DEPLOY, env=env, capture_output=True, text=True, check=False)
    if done.returncode != 0:
        raise AssertionError(done.stdout + done.stderr)
    return done.stdout


class Hello(unittest.TestCase):
    def test_it_writes_once_and_is_proven(self) -> None:
        with tempfile.TemporaryDirectory() as scratch:
            variables = {"hello_greeting": "Hi", "hello_path": f"{scratch}/hello.txt"}
            self.assertIn("changed=1", run("hello.yml", variables))
            self.assertIn("changed=0", run("hello.yml", variables))
            run("hello_prove.yml", variables)
