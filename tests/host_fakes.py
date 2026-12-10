# SPDX-License-Identifier: AGPL-3.0-only
"""Shared host-tool safety lock. Tests must explicitly substitute serial fakes."""
import os
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO not in sys.path:
    sys.path.insert(0, REPO)

os.environ["ESP_RTK_NO_DEVICE"] = "1"


class FakeSerial:
    def __init__(self, incoming=b""):
        self.incoming = incoming
        self.writes = []
        self.timeout = 1
        self.closed = False

    def read(self, size):
        result, self.incoming = self.incoming[:size], self.incoming[size:]
        return result

    def write(self, data):
        self.writes.append(data)
        return len(data)

    def close(self):
        self.closed = True


def temporary_directory(case, **options):
    """A temporary path owned by a test case, including failed setUp calls."""
    directory = tempfile.TemporaryDirectory(**options)
    case.addCleanup(directory.cleanup)
    return directory.name
