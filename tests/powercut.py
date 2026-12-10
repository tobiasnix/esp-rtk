# SPDX-License-Identifier: AGPL-3.0-only
"""Power-cut injection for the tracker and point-store flash code on the host.

Every mutating file-system step that tracking.py and pointstore.py perform
(open for writing, write, flush, truncate, close of a written file, rename,
remove, mkdir) is a numbered crash point. At crash point N the directory is
copied as it is on disk at that instant, and N and every later step raise
PowerCut, a BaseException, so no ``except Exception`` cleanup can still change
the frozen image. Data that Python still buffers is not in the copy, like an
unsynced LittleFS file after a reset. test_restore_power_cut.py also runs the
same scenario on a real LittleFS image when littlefs-python is installed.

With log=[] the injector also keeps an ordered operation trace: one tuple
(kind, path) per mutating call ("open_w", "open_a", "write", "flush",
"truncate", "close", "remove", "mkdir"; a rename is ("rename", source,
target)). maintenance_fixtures.mutation_trace builds on it (#138 D3).
"""
import os
import shutil
from unittest import mock

import pointstore
import cfg_store
import stakeout
import support
import tracking  # noqa: F401 - initializes the tracker facade for crash fixtures


class PowerCut(BaseException):
    """The supply failed; nothing after this point reaches flash."""


class _Os:
    def __init__(self, injector, real):
        self._injector, self._real = injector, real

    def __getattr__(self, name):
        return getattr(self._real, name)

    def rename(self, source, target):
        self._injector.point("rename", source, target)
        result = self._real.rename(source, target)
        if self._injector.after_rename:
            self._injector.point()
        return result

    def remove(self, path):
        self._injector.point("remove", path); return self._real.remove(path)

    def mkdir(self, path):
        self._injector.point("mkdir", path); return self._real.mkdir(path)


class _Writer:
    def __init__(self, injector, handle, path=None):
        self._injector, self._handle, self._path = injector, handle, path

    def write(self, data):
        if self._injector.fired: return None
        self._injector.point("write", self._path); return self._handle.write(data)

    def flush(self):
        # A finalizer (__del__) may still flush after the cut; nothing lands.
        if self._injector.fired: return None
        self._injector.point("flush", self._path); return self._handle.flush()

    def truncate(self, *args):
        self._injector.point("truncate", self._path); return self._handle.truncate(*args)

    def close(self):
        if self._handle.closed or self._injector.fired: return None
        # The image is frozen before this raises, so whatever the abandoned
        # handle flushes later cannot reach it.
        self._injector.point("close", self._path)
        return self._handle.close()

    def __enter__(self): return self

    def __exit__(self, *args): self.close()

    def __iter__(self): return iter(self._handle)

    def __getattr__(self, name): return getattr(self._handle, name)


class Injector:
    """Count crash points; freeze ``folder`` into ``image`` at ``crash_at``."""

    def __init__(self, folder, image=None, crash_at=None, after_rename=False,
                 extra_modules=(), log=None):
        self.folder, self.image, self.crash_at = folder, image, crash_at
        self.extra_modules = extra_modules
        self.after_rename = after_rename
        self.count, self.fired = 0, False
        self.log = log

    def point(self, kind=None, *paths):
        if self.fired: raise PowerCut()
        if self.log is not None and kind is not None:
            self.log.append((kind,) + paths)
        self.count += 1
        if self.crash_at is not None and self.count >= self.crash_at:
            shutil.copytree(self.folder, self.image)
            self.fired = True
            raise PowerCut()

    def open(self, path, mode="r", *args, **kwargs):
        writing = any(flag in mode for flag in "wa+")
        if writing: self.point("open_a" if "a" in mode else "open_w", path)
        handle = open(path, mode, *args, **kwargs)
        return _Writer(self, handle, path) if writing else handle

    def patches(self):
        fake = _Os(self, os)
        return [support.patch_module_global("tracking", "os", fake),
                mock.patch.object(pointstore, "os", fake),
                mock.patch.object(cfg_store, "os", fake),
                mock.patch.object(stakeout, "os", fake),
                support.patch_module_global("tracking", "open", self.open, create=True),
                mock.patch.object(pointstore, "open", self.open, create=True),
                mock.patch.object(cfg_store, "open", self.open, create=True),
                mock.patch.object(stakeout, "open", self.open, create=True)] + [
                    patch for module in self.extra_modules for patch in (
                        mock.patch.object(module, "os", fake),
                        mock.patch.object(module, "open", self.open, create=True))]

    def __enter__(self):
        self._active = self.patches()
        for patch in self._active: patch.start()
        return self

    def __exit__(self, *args):
        for patch in reversed(self._active): patch.stop()
