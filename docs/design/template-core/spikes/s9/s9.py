"""S9 spike: example toggle / seeded files / stack add, over v1->v2->v3."""

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path("/private/tmp/claude-501/spike-s8/s9")
COPIER = ["uvx", "--from", "copier==9.19.1", "copier"]

BASE_YML = """\
_subdirectory: template
_exclude:
  - copier.yml
  - .git
  - "{% if 'db' not in stacks %}db{% endif %}"
  - "{% if not python_example %}python/src/pkg/modules/hello{% endif %}"
__EXTRA_EXCLUDE__
_skip_if_exists:
  - README.md
  - python/README.md
  - db/README.md
  - db/seed.sql
__EXTRA_SKIP__
stacks:
  type: str
  multiselect: true
  choices: [python, db]
  default: [python]
python_example:
  type: bool
  default: true
"""

# Variant F: exclude seeded files on update when their layer was already on
# (prev answers read from the destination via _external_data).
F_EXTRA = """\
  - "{% if _copier_operation == 'update' %}README.md{% endif %}"
  - "{% if _copier_operation == 'update' and 'python' in (_external_data.prev.stacks | default([])) %}python/README.md{% endif %}"
  - "{% if _copier_operation == 'update' and 'db' in (_external_data.prev.stacks | default([])) %}db/README.md{% endif %}"
  - "{% if _copier_operation == 'update' and 'db' in (_external_data.prev.stacks | default([])) %}db/seed.sql{% endif %}"
_external_data:
  prev: .copier-answers.yml
"""
# Variant naive-F: exclude all seeded files on every update (breaks (e)?)
NF_EXTRA = """\
  - "{% if _copier_operation == 'update' %}README.md{% endif %}"
  - "{% if _copier_operation == 'update' %}python/README.md{% endif %}"
  - "{% if _copier_operation == 'update' %}db/README.md{% endif %}"
  - "{% if _copier_operation == 'update' %}db/seed.sql{% endif %}"
"""

RS_EXTRA = """\
  - "{% if _copier_operation == 'update' and 'core' not in reseed %}/README.md{% endif %}"
  - "{% if _copier_operation == 'update' and 'python' not in reseed %}/python/README.md{% endif %}"
  - "{% if _copier_operation == 'update' and 'db' not in reseed %}/db/README.md{% endif %}"
  - "{% if _copier_operation == 'update' and 'db' not in reseed %}/db/seed.sql{% endif %}"
"""
RESEED_Q = """\
reseed:
  type: yaml
  default: []
  when: false
"""

VARIANTS = {
    # hello is seeded (skip_if_exists) as the plan says
    "plan": ("", '  - "python/src/pkg/modules/hello/**"\n'),
    # hello is template-owned behind the toggle (not skip_if_exists)
    "owned_hello": ("", ""),

    "reseed": (RS_EXTRA, "", True),
    "naive": (NF_EXTRA, '  - "python/src/pkg/modules/hello/**"\n'),
}


def run(cmd, cwd, check=True):
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if check and r.returncode:
        print("FAIL", cmd, r.stdout, r.stderr, file=sys.stderr)
        raise SystemExit(1)
    return r


def git(cwd, *a):
    return run(["git", *a], cwd)


def build_template(name):
    extra_ex, extra_skip, *rs = VARIANTS[name]
    t = ROOT / f"tpl-{name}"
    shutil.rmtree(t, ignore_errors=True)
    (t / "template").mkdir(parents=True)
    git(t, "init", "-q", "-b", "main")
    yml = BASE_YML.replace("__EXTRA_EXCLUDE__\n", extra_ex).replace(
        "__EXTRA_SKIP__\n", extra_skip
    )
    if rs:
        yml += RESEED_Q
    (t / "copier.yml").write_text(yml)
    for v in (1, 2, 3):
        files = {
            "{{_copier_conf.answers_file}}.jinja": "{{ _copier_answers|to_nice_yaml }}",
            "README.md": f"root readme v{v}\n",
            "python/owned.txt": f"owned v{v}\n",
            "python/README.md": f"python readme v{v}\n",
            "python/src/pkg/modules/hello/hello.py": f"line1\nHELLO = {v}\nline3\n",
            "python/src/pkg/modules/hello/MODULE.md": "hello module\n",
            "db/compose.yaml": f"db owned v{v}\n",
            "db/README.md": f"db readme v{v}\n",
            "db/seed.sql": f"-- seed v{v}\n",
        }
        for p, c in files.items():
            f = t / "template" / p
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(c)
        git(t, "add", "-A")
        git(t, "commit", "-qm", f"v{v}")
        git(t, "tag", f"v{v}")
    return t


def copy(tpl, dst, *data):
    shutil.rmtree(dst, ignore_errors=True)
    args = [x for d in data for x in ("-d", d)]
    run(
        [
            *COPIER,
            "copy",
            "--defaults",
            "-q",
            "--vcs-ref",
            "v1",
            *args,
            str(tpl),
            str(dst),
        ],
        ROOT,
    )
    git(dst, "init", "-q", "-b", "main")
    commit(dst, "gen")


def commit(dst, msg):
    git(dst, "add", "-A")
    run(["git", "commit", "-qm", msg, "--allow-empty"], dst)


def update(dst, ref, *data):
    args = [x for d in data for x in ("-d", d)]
    r = run(
        [*COPIER, "update", "--defaults", "--vcs-ref", ref, *args], dst, check=False
    )
    note = "" if r.returncode == 0 else f" rc={r.returncode} {r.stderr.strip()[-200:]}"
    warn = (
        " WARN:" + r.stderr.strip().replace("\n", " | ")[-160:]
        if "arn" in r.stderr
        else ""
    )
    commit(dst, f"update {ref}")
    return note + warn


def state(dst, paths):
    out = []
    for p in paths:
        f = dst / p
        if f.exists():
            txt = f.read_text().replace("\n", "\\n")
            out.append(f"{p}=[{txt[:60]}]")
        else:
            out.append(f"{p}=ABSENT")
    return "; ".join(out)


H = "python/src/pkg/modules/hello/hello.py"
HM = "python/src/pkg/modules/hello/MODULE.md"


def cases(name, tpl):
    print(f"\n===== variant {name} =====")
    d = ROOT / f"{name}-a"
    copy(tpl, d)
    print(
        "(a) v2 -d python_example=false:",
        update(d, "v2", "python_example=false"),
        state(d, [H, HM]),
    )
    print(
        "(a) v3 plain:",
        update(d, "v3"),
        state(d, [H, HM]),
        "| answers:",
        (d / ".copier-answers.yml").read_text().replace("\n", " "),
    )

    d = ROOT / f"{name}-b"
    copy(tpl, d)
    shutil.rmtree(d / "python/src/pkg/modules/hello")
    commit(d, "rm hello")
    print("(b) deleted hello, v2:", update(d, "v2"), state(d, [H]))
    print("(b) v3:", update(d, "v3"), state(d, [H]))

    d = ROOT / f"{name}-c"
    copy(tpl, d)
    (d / H).write_text("line1\nHELLO = 1\nline3\nmy edit\n")
    commit(d, "edit hello")
    print(
        "(c) edited hello, v2 toggle off:",
        update(d, "v2", "python_example=false"),
        state(d, [H, HM]),
    )
    print("(c) status:", git(d, "status", "--short").stdout.strip())
    print("(c) v3:", update(d, "v3"), state(d, [H, HM]))

    d = ROOT / f"{name}-c2"
    copy(tpl, d)
    (d / H).write_text("line1\nHELLO = 1\nline3\nmy edit\n")
    commit(d, "edit hello")
    print("(c2) edited hello, v2 toggle stays on:", update(d, "v2"), state(d, [H]))

    d = ROOT / f"{name}-d"
    copy(tpl, d)
    git(d, "mv", "python/src/pkg/modules/hello", "python/src/pkg/modules/notes")
    commit(d, "move to notes")
    print(
        "(d) moved to notes, v2 toggle off:",
        update(d, "v2", "python_example=false"),
        state(
            d,
            [
                H,
                "python/src/pkg/modules/notes/hello.py",
                "python/src/pkg/modules/notes/MODULE.md",
            ],
        ),
    )
    print(
        "(d) v3:",
        update(d, "v3"),
        state(d, [H, "python/src/pkg/modules/notes/hello.py"]),
    )

    d = ROOT / f"{name}-e"
    copy(tpl, d)
    print(
        "(e) v2 add db:",
        update(d, "v2", "stacks=[python, db]", *(["reseed=[db]"] if name == "reseed" else [])),
        state(d, ["db/compose.yaml", "db/README.md", "db/seed.sql"]),
    )
    (d / "db/README.md").write_text("my db readme\n")
    commit(d, "edit db readme")
    print(
        "(e) v3:",
        update(d, "v3"),
        state(d, ["db/compose.yaml", "db/README.md", "db/seed.sql"]),
    )

    d = ROOT / f"{name}-e0"
    copy(tpl, d)
    print(
        "(e0) v2 add db with no version bump? (v1->v1):",
        update(d, "v1", "stacks=[python, db]", *(["reseed=[db]"] if name == "reseed" else [])),
        state(d, ["db/compose.yaml", "db/README.md", "db/seed.sql"]),
    )

    d = ROOT / f"{name}-f"
    copy(tpl, d, "stacks=[python, db]")
    (d / "README.md").unlink()
    (d / "db/seed.sql").unlink()
    (d / "python/README.md").write_text("my python readme\n")
    commit(d, "delete/edit seeds")
    print(
        "(f) deleted README+seed.sql, edited py README, v2:",
        update(d, "v2"),
        state(
            d,
            [
                "README.md",
                "db/seed.sql",
                "python/README.md",
                "python/owned.txt",
                "db/README.md",
            ],
        ),
    )
    print(
        "(f) v3:",
        update(d, "v3"),
        state(d, ["README.md", "db/seed.sql", "python/README.md", "python/owned.txt"]),
    )
    print("(f) answers:", (d / ".copier-answers.yml").read_text().replace("\n", " "))
    print("(f2) explicit reseed=[core, db]:", update(d, "v3", "reseed=[core, db]"), state(d, ["README.md", "db/seed.sql", "python/README.md"]))
    d = ROOT / f"{name}-g"
    copy(tpl, d)
    (d / "python/owned.txt").unlink()
    commit(d, "delete owned")
    print(
        "(g) deleted owned file, v2:", update(d, "v2"), state(d, ["python/owned.txt"])
    )


if __name__ == "__main__":
    ROOT.mkdir(parents=True, exist_ok=True)
    for name in sys.argv[1:] or VARIANTS:
        cases(name, build_template(name))
