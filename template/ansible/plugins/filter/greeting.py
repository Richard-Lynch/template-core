# GNU General Public License v3.0+ (see https://www.gnu.org/licenses/gpl-3.0.txt)
# SPDX-License-Identifier: GPL-3.0-or-later
"""An example filter (seeded by template-core): replace it with your own."""

from __future__ import annotations


def greeting(name: str) -> str:
    """Return the greeting for ``name``."""
    return f"hello, {name}"


class FilterModule:
    """The collection's example filters."""

    def filters(self) -> dict:
        return {"greeting": greeting}
