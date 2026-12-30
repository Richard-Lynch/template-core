# managed by template-core
"""Fetch pinned OpenArtifact collections without running an installer or importing project code.

Run the trusted copy with isolated Python. The caller supplies the trusted endpoint and approved names
on main. The untrusted lock may select versions of those names. Only original, verified archives leave
this process. A populated destination must already match the lock exactly.
"""

import argparse
import hashlib
import http.client
import json
import os
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlencode, urlsplit

GROUP = re.compile(
    r"(https://[a-zA-Z0-9][a-zA-Z0-9.-]*(?::([0-9]{1,5}))?)/repos/[a-zA-Z0-9][a-zA-Z0-9_.-]*/api/"
)
ISSUER = re.compile(r"https://[a-zA-Z0-9.-]+\.actions\.githubusercontent\.com/[^#]+")
FQCN = re.compile(r"[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*")
VERSION = re.compile(r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}")
DIGEST = re.compile(r"[a-f0-9]{64}")
LIMIT = 32 * 1024 * 1024


class FetchError(ValueError):
    """Only fixed diagnostics or the operation and HTTP status may reach the caller."""


def require(ok: object, message: str) -> None:
    if not ok:
        raise FetchError(message)


@dataclass(frozen=True)
class Pin:
    name: str
    version: str
    sha256: str

    @property
    def filename(self) -> str:
        return f"{self.name.replace('.', '-')}-{self.version}.tar.gz"


def unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = dict(pairs)
    require(len(result) == len(pairs), "duplicate JSON field")
    return result


def read_lock(path: Path) -> list[Pin]:
    """Validate the complete lock before looking up any credentials or collection."""
    require(not path.is_symlink() and path.is_file(), "missing or unsafe collection lock")
    try:
        document = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique)
    except (ValueError, RecursionError):
        raise FetchError("invalid collection lock JSON") from None
    require(isinstance(document, dict) and document.keys() == {"collections"},
            "invalid collection lock")
    entries = document["collections"]
    require(isinstance(entries, list), "expected a collections list")
    pins = []
    names = set()
    for row in entries:
        require(
            isinstance(row, dict) and row.keys() == {"name", "version", "sha256"}
            and all(isinstance(value, str) for value in row.values())
            and FQCN.fullmatch(row["name"]) and VERSION.fullmatch(row["version"])
            and DIGEST.fullmatch(row["sha256"]),
            "invalid collection pin",
        )
        pin = Pin(**row)
        require(pin.name not in names, "duplicate collection")
        names.add(pin.name)
        pins.append(pin)
    return pins


def field(name: str) -> str:
    value = os.environ.get(name, "")
    require(value.strip() and value.isascii() and value.isprintable(), f"missing or invalid {name}")
    return value


def op(*args: str) -> object:
    allowed = ("HOME", "PATH", "OP_ACCOUNT", "OP_SERVICE_ACCOUNT_TOKEN")
    result = subprocess.run(
        ["op", "item", *args, "--vault", field("OPENARTIFACT_READ_VAULT"), "--format", "json"],
        env={key: os.environ[key] for key in allowed if key in os.environ},
        stdin=subprocess.DEVNULL, capture_output=True, timeout=45, check=False,
    )
    require(result.returncode == 0, "1Password reader unavailable")
    return json.loads(result.stdout, object_pairs_hook=unique)


def local_reader() -> dict[str, str]:
    title = field("OPENARTIFACT_READ_ITEM")

    def active(item: dict) -> bool:
        return (item["title"] == title and item.get("state", "ACTIVE") == "ACTIVE"
                and item.get("archived", False) is False)

    def resolve(*flags: str) -> str:
        rows = op("list", *flags)
        require(isinstance(rows, list), "invalid 1Password item list")
        matches = [row for row in rows if row["title"].strip().casefold() == title.casefold()]
        require(len(matches) == 1 and active(matches[0]), "missing or ambiguous 1Password reader")
        uid = matches[0]["id"]
        require(re.fullmatch(r"[a-z2-7]{26}", uid), "invalid 1Password item ID")
        return uid

    uid = resolve("--include-archive")
    require(uid == resolve(), "conflicting 1Password reader")
    item = op("get", uid, "--reveal")
    require(
        isinstance(item, dict) and active(item) and item["id"] == uid
        and item["category"] == "API_CREDENTIAL" and type(item["version"]) is int,
        "unexpected 1Password reader",
    )
    fields = [f for f in item["fields"] if "credential" in (f.get("id"), f.get("label"))]
    require(
        len(fields) == 1 and fields[0]["id"] == "credential" and fields[0]["type"] == "CONCEALED"
        and re.fullmatch(r"oa_dep_[a-f0-9]{64}", fields[0]["value"]),
        "invalid 1Password credential",
    )
    return {"Authorization": "Bearer " + fields[0]["value"]}


def request(label: str, url: str, headers: dict[str, str], body: bytes | None = None,
            *, limit: int = 1024 * 1024, expected: int = 200) -> bytes:
    # URLs come from the validated group and issuer only. No redirects or ambient credentials.
    parts = urlsplit(url)
    client = http.client.HTTPSConnection(parts.netloc, timeout=60)
    try:
        path = parts.path + ("?" + parts.query if parts.query else "")
        client.request("POST" if body else "GET", path, body, headers)
        result = client.getresponse()
        require(result.status == expected, f"{label} failed (HTTP {result.status})")
        raw = result.read(limit + 1)
        require(len(raw) <= limit, f"{label} response too large")
        return raw
    finally:
        client.close()


def github_reader(origin: str) -> dict[str, str]:
    access = {"CF-Access-Client-Id": field("OA_ACCESS_ID"),
              "CF-Access-Client-Secret": field("OA_ACCESS_SECRET")}
    audience = field("OPENARTIFACT_READ_AUDIENCE")
    policy = field("OPENARTIFACT_READ_POLICY")
    issuer = field("ACTIONS_ID_TOKEN_REQUEST_URL")
    require(ISSUER.fullmatch(issuer), "invalid Actions OIDC provider")
    url = issuer + ("&" if "?" in issuer else "?") + urlencode({"audience": audience})
    auth = {"Authorization": "Bearer " + field("ACTIONS_ID_TOKEN_REQUEST_TOKEN")}
    token = json.loads(request("OIDC", url, auth), object_pairs_hook=unique)["value"]
    require(isinstance(token, str) and token.strip(), "missing Actions identity")
    raw = request(
        "token exchange", origin + "/api/v1/auth/oidc/exchange",
        access | {"Content-Type": "application/json"},
        json.dumps({"policy": policy, "token": token}).encode(),
    )
    grant = json.loads(raw, object_pairs_hook=unique)
    require(
        grant["token_kind"] == "deploy" and grant["token_type"] == "Bearer"
        and type(grant["expires_in"]) is int and 0 < grant["expires_in"] <= 600
        and re.fullmatch(r"oa_dep_[a-f0-9]{64}", grant["access_token"]),
        "expected temporary read access for at most 600 seconds",
    )
    return access | {"Authorization": "Bearer " + grant["access_token"]}


def download(api: str, auth: dict[str, str], pin: Pin) -> bytes:
    version = api + f"v3/collections/{pin.name.replace('.', '/')}/versions/{pin.version}/"
    archive = api + "v3/artifacts/collections/" + pin.filename
    detail = json.loads(request("collection metadata", version, auth), object_pairs_hook=unique)
    artifact = detail["artifact"]
    size = artifact["size"]
    require(
        detail["version"] == pin.version and detail["download_url"] == archive
        and artifact["filename"] == pin.filename and artifact["sha256"] == pin.sha256
        and type(size) is int and 0 < size <= LIMIT,
        "collection metadata does not match the lock and registry",
    )
    data = request("collection download", archive, auth, limit=size)
    require(len(data) == size and hashlib.sha256(data).hexdigest() == pin.sha256,
            "collection download does not match its size and digest")
    return data


def verify(directory: Path, pins: list[Pin]) -> None:
    require(not directory.is_symlink() and directory.is_dir(), "missing or unsafe cache directory")
    require({p.name for p in directory.iterdir()} == {p.filename for p in pins},
            "cached archive set differs from lock")
    for pin in pins:
        path = directory / pin.filename
        require(not path.is_symlink() and path.is_file() and path.stat().st_size <= LIMIT,
                "unsafe cached archive")
        with path.open("rb") as stream:
            require(hashlib.file_digest(stream, "sha256").hexdigest() == pin.sha256,
                    "cached archive digest differs from lock")


def fetch(pins: list[Pin], dest: Path, url: str, *, github: bool) -> None:
    if github:
        repo = field("GITHUB_REPOSITORY")
        workflow = f"{repo}/.github/workflows/ansible-read.yml@refs/heads/main"
        require(
            field("GITHUB_ACTIONS") == "true" and field("GITHUB_EVENT_NAME") in {"push", "workflow_dispatch", "schedule"}
            and field("GITHUB_REF") == "refs/heads/main"
            and field("GITHUB_WORKFLOW_REF") == workflow,
            "expected trusted collection workflow on main",
        )
    else:
        require(not os.environ.get("GITHUB_ACTIONS") and not os.environ.get("CI"),
                "local collection reader unavailable in CI")
    group = GROUP.fullmatch(url)
    require(group and (not group[2] or 1 <= int(group[2]) <= 65535), "invalid OpenArtifact URL")
    require(not dest.is_symlink() and (not dest.exists() or dest.is_dir()), "unsafe destination")
    if dest.exists() and any(dest.iterdir()):
        verify(dest, pins)
        return
    dest.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        incoming = Path(tmp) / "archives"
        incoming.mkdir(mode=0o700)
        if pins:
            auth = github_reader(group[1]) if github else local_reader()
            for pin in pins:
                (incoming / pin.filename).write_bytes(download(url, auth, pin))
            if github and field("GITHUB_EVENT_NAME") == "workflow_dispatch":
                # Exercise the upload permission with no file. Never offer bytes to publish.
                request("reader write denial", url + "v3/artifacts/collections/",
                        auth | {"Content-Type": "multipart/form-data; boundary=check"},
                        b"--check--\r\n", expected=403)
                print("Reader verified. Upload refused (HTTP 403).")
        try:
            incoming.rename(dest)
        except OSError:
            # Concurrent checks can populate the same cache. Accept only the complete, verified set.
            if not dest.is_dir():
                raise
            verify(dest, pins)
            print("Verified a concurrently populated collection cache.", file=sys.stderr)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--lock", type=Path, required=True)
    parser.add_argument("--dest", type=Path, required=True)
    parser.add_argument("--url", default="")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--github", action="store_true")
    mode.add_argument("--op", action="store_true")
    mode.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    try:
        pins = read_lock(args.lock)
        if args.github:
            trusted = read_lock(Path(__file__).with_name("collections.lock.json"))
            require(pins and {pin.name for pin in pins} <= {pin.name for pin in trusted},
                    "only public dependency names approved on main may be exported")
        if args.offline:
            verify(args.dest, pins)
        else:
            fetch(pins, args.dest, args.url, github=args.github)
    except FetchError as error:
        sys.exit(str(error))
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError,
            subprocess.SubprocessError, http.client.HTTPException):
        sys.exit("Collection fetch failed. Check paths, reader access and registry responses.")


if __name__ == "__main__":
    main()
