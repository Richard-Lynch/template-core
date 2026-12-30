"""A populated Ansible project, as a repo has one before it takes the ansible-project stack.

Synthetic: names under example.invalid, addresses from RFC 5737's documentation range. It has files
at the very paths of the template's example (`site.yml`, `roles/workspace/`), with contents of its
own, an executable, and a role that installs a page the repo builds.
"""

import hashlib
from pathlib import Path

ROOT = "ansible"
LOCAL_EDIT = "# a local edit\n"

FILES = {
    "README.md": "# Our fleet\n",
    "ansible.cfg": "[defaults]\ninventory = inventory\nroles_path = roles\n",
    ".ansible-lint": "---\nprofile: production\nexclude_paths: [.ansible/]\n",
    "site.yml": """---
- name: Racks
  hosts: racks
  gather_facts: false
  roles:
    - role: workspace
    - role: page
""",
    "playbooks/look.yml": """---
- name: Look at a rack
  hosts: racks
  gather_facts: false
  tasks:
    - name: Is it there
      ansible.builtin.ping:
""",
    "inventory/hosts.yml": """---
all:
  children:
    racks:
      hosts:
        north.example.invalid:
          ansible_host: 192.0.2.10
        south.example.invalid:
          ansible_host: 192.0.2.11
""",
    "inventory/group_vars/racks.yml": "---\nrack_base: /srv/racks\n",
    "roles/workspace/defaults/main.yml": '---\nworkspace_mode: "0755"\n',
    "roles/workspace/tasks/main.yml": """---
- name: Make our own kind of workspace
  ansible.builtin.file:
    path: "{{ rack_base }}"
    state: directory
    mode: "{{ workspace_mode }}"
""",
    "roles/workspace/meta/argument_specs.yml": """---
argument_specs:
  main:
    short_description: Our own workspace.
    options:
      workspace_mode:
        type: str
        default: "0755"
        description: The mode.
""",
    "roles/page/tasks/main.yml": """---
- name: Install the page that `make page` builds
  ansible.builtin.copy:
    src: index.html
    dest: "{{ rack_base }}/index.html"
    mode: "0644"
""",
    "page/build.py": """#!/usr/bin/env python3
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE.parent / "roles" / "page" / "files" / "index.html"
OUT.parent.mkdir(exist_ok=True)
OUT.write_text((HERE / "page.txt").read_text().upper())
print("the page is built")
""",
    "page/page.txt": "<p>racks</p>\n",
    ".gitignore": "/roles/page/files/\n/.ansible/\n",
    "molecule/racks/molecule.yml": """---
driver:
  name: default
  options:
    managed: false
    ansible_connection_options:
      ansible_connection: local
platforms:
  - name: rack-one
    groups: [racks]
  - name: rack-two
    groups: [racks]
prerun: false
scenario:
  converge_sequence: [converge]
  test_sequence: [syntax] # leaves out everything that proves something
provisioner:
  name: ansible
  inventory:
    group_vars:
      all:
        ansible_python_interpreter: "{{ ansible_playbook_python }}"
    host_vars:
      rack-one:
        rack_base: ${MOLECULE_EPHEMERAL_DIRECTORY}/one
      rack-two:
        rack_base: ${MOLECULE_EPHEMERAL_DIRECTORY}/two
        workspace_mode: "0700"
verifier:
  name: ansible
""",
    "molecule/racks/converge.yml": """---
- name: Converge
  import_playbook: ../../site.yml
""",
    "molecule/racks/verify.yml": """---
- name: Verify
  hosts: racks
  gather_facts: false
  tasks:
    - name: Read the installed page
      ansible.builtin.slurp:
        src: "{{ rack_base }}/index.html"
      register: verify_page

    - name: It is the built one
      ansible.builtin.assert:
        that: verify_page.content | b64decode == "<P>RACKS</P>\\n"
""",
}
EXECUTABLE = "page/build.py"

BUILD_TARGET = """
ANSIBLE_PROJECT_BUILD := page
ifeq ($(IN_DEVCONTAINER),1)
.PHONY: page
page: ## build the page that the role installs
\tpython3 ansible/page/build.py
endif
"""


def populate(repo: Path, root: str = ROOT) -> Path:
    """Write the populated project into ``repo`` at ``root``."""
    tree = repo / root
    for name, text in FILES.items():
        path = tree / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    (tree / EXECUTABLE).chmod(0o755)
    return tree


def fingerprint(tree: Path) -> dict[str, tuple[str, int]]:
    """Each file below ``tree``: its content's hash and its mode."""
    return {
        str(path.relative_to(tree)): (
            hashlib.sha256(path.read_bytes()).hexdigest(),
            path.stat().st_mode & 0o777,
        )
        for path in sorted(tree.rglob("*"))
        if path.is_file() and ".git" not in path.relative_to(tree).parts
    }


def replace(path: Path, old: str, new: str) -> None:
    """Edit ``path``; the text to replace has to be there once."""
    text = path.read_text()
    assert text.count(old) == 1, (path, old)
    path.write_text(text.replace(old, new))
