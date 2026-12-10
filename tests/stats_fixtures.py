# SPDX-License-Identifier: AGPL-3.0-only
"""Read the declared Python board inventory for host source assertions."""
import host_fakes  # noqa: F401 - initializes host import path and device fakes
import os

import push
from host_fakes import REPO


def board_sources():
    sources = {}
    for name in push.BOARD_FILES:
        if name.endswith(".py"):
            with open(os.path.join(REPO, name), encoding="utf-8") as fh:
                sources[name] = fh.read()
    return sources
