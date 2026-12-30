# managed by template-core: edit template/ansible/collection_source.py, then make dogfood
"""One optional Galaxy server for the collection and deploy stacks. No version policy here."""

import hashlib
import os
import re
import subprocess
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

PUBLIC = "https://galaxy.ansible.com/"
ENDPOINT = "OPENARTIFACT_ANSIBLE_URL"
TOKEN = "OPENARTIFACT_ANSIBLE_TOKEN"
SOURCE = "ANSIBLE_COLLECTION_SOURCE"
REPO = r"/repos/[a-zA-Z0-9_][a-zA-Z0-9_.-]*/api/"
HOST = r"https://[a-zA-Z0-9][a-zA-Z0-9.-]*(?::([0-9]{1,5}))?"
# Only on a disposable, isolated runner. The relay authenticates upstream, never ansible.
RELAY = r"http://127\.0\.0\.1:([0-9]{1,5})/[a-f0-9]{32}"
FQCN = re.compile(r"[a-zA-Z0-9_]+\.[a-zA-Z0-9_]+")


class SourceError(Exception):
    """A source was selected but cannot be used safely."""


@dataclass(frozen=True)
class Source:
    url: str = field(repr=False)

    @property
    def key(self) -> str:
        return hashlib.sha256(self.url.encode()).hexdigest()[:16]

    def install(self, directory: Path, destination: Path, wanted: list[str]) -> None:
        """Only the installer sees the token. No home config, ambient servers, cache or public retry."""
        env = {k: os.environ[k] for k in ("PATH", "LANG", "LC_ALL", "TMPDIR", "SSL_CERT_FILE") if k in os.environ}
        if self.url.startswith("https:") and self.url != PUBLIC:
            env["ANSIBLE_GALAXY_SERVER_SELECTED_TOKEN"] = AUTH[TOKEN]
        with tempfile.TemporaryDirectory() as home:
            config = Path(home) / "ansible.cfg"
            config.write_text("[defaults]\n")
            env.update(
                HOME=home,
                ANSIBLE_CONFIG=str(config),
                ANSIBLE_COLLECTIONS_PATH=str(destination),
                ANSIBLE_COLLECTIONS_SCAN_SYS_PATH="false",
                ANSIBLE_GALAXY_SERVER_LIST="selected",
                ANSIBLE_GALAXY_SERVER_SELECTED_URL=self.url,
            )
            argv = ["ansible-galaxy", "collection", "install", "--no-cache", "-p", str(destination), *wanted]
            done = subprocess.run(
                argv, cwd=directory, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False,
            )
        if done.returncode:
            server = "Galaxy" if self.url == PUBLIC else "OpenArtifact"
            msg = f"{server} install failed (exit {done.returncode}): check access, versions and digests"
            raise SourceError(msg)


# Do not pass either value to any child process, including plays and tests.
AUTH = {name: os.environ.pop(name) for name in (ENDPOINT, TOKEN) if name in os.environ}


def selected() -> Source | None:
    """No setting preserves an existing project's installation, including offline staging."""
    choice = os.environ.get(SOURCE, "")
    if choice == "galaxy":
        return Source(PUBLIC)
    if not choice and not AUTH:
        return None
    if choice not in ("", "openartifact"):
        raise SourceError("ANSIBLE_COLLECTION_SOURCE must be galaxy or openartifact")
    url = AUTH.get(ENDPOINT, "")
    relay = re.fullmatch(RELAY + REPO, url) if choice else None
    endpoint = relay or re.fullmatch(HOST + REPO, url)
    if not endpoint or (endpoint[1] and not 1 <= int(endpoint[1]) <= 65535):
        raise SourceError("OPENARTIFACT_ANSIBLE_URL must be https://HOST/repos/NAME/api/")
    if relay and TOKEN in AUTH:
        raise SourceError("a loopback relay must not receive OPENARTIFACT_ANSIBLE_TOKEN")
    if not relay and (TOKEN not in AUTH or not AUTH[TOKEN].strip()):
        raise SourceError("OpenArtifact needs OPENARTIFACT_ANSIBLE_TOKEN")
    return Source(url)


def validate_requirements(path: Path) -> None:
    """A source, URL or local path in a requirement overrides even a one-server list."""
    import yaml  # ansible-core's dependency, absent on a bare runner doing only a deploy plan

    try:
        document = yaml.safe_load(path.read_bytes())
    except yaml.YAMLError as error:
        raise SourceError("cannot parse requirements.yml") from error
    entries = document.get("collections") if isinstance(document, Mapping) else None
    if not isinstance(entries, list):
        raise SourceError("requirements.yml needs a collections list")
    for entry in entries:
        if (
            not isinstance(entry, Mapping)
            or entry.keys() - {"name", "version"}
            or not isinstance(entry.get("name"), str)
            or not FQCN.fullmatch(entry["name"])
        ):
            raise SourceError("requirements.yml must use collection names and versions only")
