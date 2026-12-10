# SPDX-License-Identifier: AGPL-3.0-only
"""Shared fixtures for config; no test discovery or device access."""

import support  # noqa: F401 - initializes host paths and MicroPython fakes
from unittest import mock
import cfg_store

class _RecordedFile:
    """Proxy around a real file that records write, flush and close."""

    def __init__(self, fh, path, events, fail_flush):
        self._fh, self._path, self._events = fh, path, events
        self._fail_flush = fail_flush

    def write(self, data):
        self._events.append(("write", self._path))
        return self._fh.write(data)

    def flush(self):
        self._events.append(("flush", self._path))
        self._fh.flush()
        if self._fail_flush is not None:
            raise self._fail_flush

    def read(self, *args):
        return self._fh.read(*args)

    def close(self):
        self._events.append(("close", self._path))
        self._fh.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False


def record_file_events(test_case, fail_flush=None):
    """Record cfg_store's file writes, flushes, closes and renames in call order.

    Patches cfg_store.open and cfg_store.os.rename for the rest of the test.
    With fail_flush, the proxy's flush() raises that exception after the data
    has been handed to the real file."""
    events = []
    real_open = open
    real_rename = cfg_store.os.rename

    def recording_open(path, *args, **kwargs):
        return _RecordedFile(real_open(path, *args, **kwargs), path, events, fail_flush)

    def recording_rename(source, target):
        events.append(("rename", source, target))
        return real_rename(source, target)

    for patcher in (mock.patch.object(cfg_store, "open", recording_open, create=True),
                    mock.patch.object(cfg_store.os, "rename", recording_rename)):
        patcher.start()
        test_case.addCleanup(patcher.stop)
    return events


__all__ = [
    '_RecordedFile',
    'record_file_events',
]
