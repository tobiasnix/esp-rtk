# SPDX-License-Identifier: AGPL-3.0-only
"""Run tracking.py and pointstore.py on a LittleFS image (littlefs-python).

The device uses LittleFS v2 through MicroPython's VFS: a write goes straight
into the LittleFS file cache, flush() is lfs_file_sync and only sync or close
commits file data; rename and remove are atomic metadata commits. Volume
mounts the same C library on a RAM image with the device's geometry and maps
the few os and open() calls the tracker uses onto it. A power cut before
block write N (program or erase) is a copy of the image taken just before
that write: exactly the flash content at the instant of the cut. The run goes
on undisturbed (LittleFS asserts if it is fed errors and used further), so one
run yields the images for every requested cut; only those copies are booted.

The volume also counts block-device read, program and erase calls (on the
device the cost of a storage call is dominated by its read calls), can log
them per os/file operation (op_log, see storage_budget_fixtures.per_op_stats),
can be mounted with another geometry and block count, and with
truncate=False models MicroPython files, which have no truncate(). Readers
offer readinto() like the device stream; with streaming=True binary reads
go to flash as they happen instead of taking the whole file at open.
"""
import errno
import os as _real_os
from unittest import mock

import pointstore
import cfg_store
import stakeout
import support
import tracking  # noqa: F401 - initializes the tracker facade for crash fixtures

from littlefs import FileHandle, LittleFS, UserContext, lfs
from littlefs.errors import LittleFSError

_FLAG = lfs.LFSFileFlag
# MicroPython's VFS flags; littlefs-python's own "a" mode does not create.
_FLAGS = {"w": _FLAG.wronly | _FLAG.creat | _FLAG.trunc,
          "a": _FLAG.wronly | _FLAG.creat | _FLAG.append,
          "r+": _FLAG.rdwr}

# MicroPython's VfsLfs2 defaults on the ESP32-S3: 4 KiB blocks, 32-byte read
# and program units, 32-byte lookahead, cache 4 * max(read, prog).
GEOMETRY = {"block_size": 4096, "read_size": 32, "prog_size": 32, "cache_size": 128,
            "lookahead_size": 32, "block_cycles": 100}
# The tuned remount of #41 Batch B: 1 KiB reads, 256-byte lookahead.
TUNED_GEOMETRY = dict(GEOMETRY, read_size=1024, cache_size=4096, lookahead_size=256)
BLOCKS = 96


class _Recorder(UserContext):
    def __init__(self, buffer):
        super().__init__(buffer=buffer)
        self.writes, self.cuts, self.images = 0, (), {}
        self.reads = self.progs = self.erases = 0

    def read(self, cfg, block, off, size):
        self.reads += 1
        start = block * cfg.block_size + off
        return self.buffer[start:start + size]

    def _spend(self):
        if self.writes in self.cuts:
            self.images[self.writes] = bytes(self.buffer)
        self.writes += 1

    def prog(self, cfg, block, off, data):
        self._spend(); self.progs += 1
        start = block * cfg.block_size + off
        self.buffer[start:start + len(data)] = data
        return 0

    def erase(self, cfg, block):
        self._spend(); self.erases += 1
        start = block * cfg.block_size
        self.buffer[start:start + cfg.block_size] = b"\xff" * cfg.block_size
        return 0


def _os_error(error, path):
    # LittleFS error codes are negative errno values (LFS_ERR_NOENT = -2).
    code = -getattr(error, "code", -errno.EIO)
    return OSError(code if code > 0 else errno.EIO, str(error), path)


class _Reader:
    """Read mode: the file content as of open, with byte offsets like the device."""

    def __init__(self, data, binary):
        self.data, self.binary, self.position, self.closed = data, binary, 0, False

    def _out(self, raw): return raw if self.binary else raw.decode("utf-8")

    def read(self, size=-1):
        end = len(self.data) if size is None or size < 0 else self.position + size
        raw = self.data[self.position:end]; self.position += len(raw)
        return self._out(raw)

    def readinto(self, buffer):
        """The device stream's readinto: fills buffer from the position, returns the count."""
        raw = self.data[self.position:self.position + len(buffer)]
        buffer[:len(raw)] = raw; self.position += len(raw)
        return len(raw)

    def readline(self):
        end = self.data.find(b"\n", self.position)
        end = len(self.data) if end < 0 else end + 1
        raw = self.data[self.position:end]; self.position = end
        return self._out(raw)

    def __iter__(self):
        while True:
            line = self.readline()
            if not line: return
            yield line

    def seek(self, offset, whence=0):
        self.position = offset if whence == 0 else (
            self.position + offset if whence == 1 else len(self.data) + offset)
        return self.position

    def tell(self): return self.position

    def close(self): self.closed = True

    def __enter__(self): return self

    def __exit__(self, *args): self.close()


class _StreamReader:
    """Binary read mode that reads flash as it goes (Volume(streaming=True), #138 B4).

    Like a device file opened for reading it has no flush and writes nothing;
    every read or readinto call reads the LittleFS file at its position."""

    def __init__(self, raw, path, volume):
        self.raw, self.path, self.volume, self.closed = raw, path, volume, False

    def _call(self, name, function, *args):
        try: return self.volume._measured(name, function, *args)
        except LittleFSError as error: raise _os_error(error, self.path)

    def read(self, size=-1):
        if size is None or size < 0: return self._call("read", self.raw.readall)
        return self._call("read", self.raw.read, size)

    def readinto(self, buffer):
        return self._call("read", self.raw.readinto, buffer)

    def seek(self, offset, whence=0): return self._call("seek", self.raw.seek, offset, whence)

    def tell(self): return self.raw.tell()

    def close(self):
        if not self.closed:
            self.closed = True
            self._call("close", self.raw.close)

    def __enter__(self): return self

    def __exit__(self, *args): self.close()


class _Writer:
    def __init__(self, raw, binary, path, volume=None):
        self.raw, self.binary, self.path, self.closed = raw, binary, path, False
        self.volume = volume

    def _call(self, function, *args, name=None):
        try:
            if self.volume is None or name is None: return function(*args)
            return self.volume._measured(name, function, *args)
        except LittleFSError as error: raise _os_error(error, self.path)

    def write(self, data):
        return self._call(self.raw.write, data if self.binary else data.encode("utf-8"),
                          name="write")

    def flush(self): return self._call(self.raw.flush, name="flush")

    def seek(self, offset, whence=0): return self._call(self.raw.seek, offset, whence)

    def tell(self): return self._call(self.raw.tell)

    def truncate(self, size=None):
        if size is not None: self.seek(size)
        return self._call(self.raw.truncate)

    def close(self):
        if not self.closed:
            self.closed = True
            self._call(self.raw.close, name="close")

    def __enter__(self): return self

    def __exit__(self, *args): self.close()


class _DeviceWriter(_Writer):
    """A MicroPython file: no truncate() (extmod/vfs_lfsx_file.c)."""

    def __getattribute__(self, name):
        if name == "truncate":
            raise AttributeError("'TextIOWrapper' object has no attribute 'truncate'")
        return object.__getattribute__(self, name)


class Volume:
    """A mounted LittleFS image plus the os/open shims for the flash code."""

    def __init__(self, image=None, extra_modules=(), geometry=None, blocks=None, truncate=True,
                 streaming=False):
        self.extra_modules = extra_modules
        # Binary reads through _StreamReader instead of the whole file at open.
        self.streaming = streaming
        self.geometry = dict(GEOMETRY if geometry is None else geometry)
        fresh = image is None
        self.blocks = (blocks or BLOCKS) if fresh else len(image) // self.geometry["block_size"]
        self.truncate = truncate
        # None, or a list of (name, reads, progs, erases) per os/file operation.
        self.op_log = None
        self.context = _Recorder(bytearray(b"\xff" * (self.geometry["block_size"] * self.blocks))
                               if fresh else bytearray(image))
        self.fs = LittleFS(self.context, mount=False, block_count=self.blocks, **self.geometry)
        if fresh: self.fs.format()
        self.fs.mount()

    def counters(self):
        """Block-device calls since the image was mounted."""
        context = self.context
        return {"reads": context.reads, "progs": context.progs, "erases": context.erases}

    def _measured(self, name, function, *args):
        log = self.op_log
        if log is None: return function(*args)
        context = self.context
        before = (context.reads, context.progs, context.erases)
        try: return function(*args)
        finally:
            log.append((name, context.reads - before[0], context.progs - before[1],
                        context.erases - before[2]))

    def cut_before(self, *writes):
        """Record the image before each of these block writes (0-based)."""
        self.context.cuts = set(writes)

    def images(self):
        """{write: image} for the recorded cuts; a cut past the end is the final image."""
        images = dict(self.context.images)
        for write in self.context.cuts:
            images.setdefault(write, self.image())
        return images

    def image(self): return bytes(self.context.buffer)

    @staticmethod
    def _path(path): return "/" if path in ("", ".") else path

    def open(self, path, mode="r", *args, **kwargs):
        return self._measured("open", self._open, path, mode)

    def _open(self, path, mode):
        binary = "b" in mode
        try:
            if mode.replace("b", "") == "r":
                if binary and self.streaming:
                    return _StreamReader(self.fs.open(path, "rb", buffering=0), path, self)
                with self.fs.open(path, "rb", buffering=0) as source:
                    return _Reader(source.readall(), binary)
            handle = lfs.file_open(self.fs.fs, path, _FLAGS[mode.replace("b", "").replace("t", "")])
            return (_Writer if self.truncate else _DeviceWriter)(
                FileHandle(self.fs.fs, handle), binary, path, self)
        except LittleFSError as error:
            raise _os_error(error, path)
        except FileNotFoundError:
            # littlefs-python read mode raises an errno-less Python exception.
            raise OSError(errno.ENOENT, "No such file", path)

    # The os functions tracking.py and pointstore.py call.
    def listdir(self, path="."):
        return self._measured("listdir", self._listdir, path)

    def _listdir(self, path):
        try: return self.fs.listdir(self._path(path))
        except LittleFSError as error: raise _os_error(error, path)
        except FileNotFoundError: raise OSError(errno.ENOENT, "No such file", path)

    def ilistdir(self, path="."):
        """MicroPython's lazy listing: (name, type, inode) per entry, one at a time.

        A missing folder raises at the call, as on the device."""
        self._measured("ilistdir", self._stat, path)
        entries = self.fs.scandir(self._path(path))

        def items():
            try:
                for entry in entries:
                    yield (entry.name, 0x4000 if entry.type == 2 else 0x8000, 0)
            except LittleFSError as error: raise _os_error(error, path)
        return items()

    def stat(self, path):
        return self._measured("stat", self._stat, path)

    def _stat(self, path):
        try: value = self.fs.stat(self._path(path))
        except LittleFSError as error: raise _os_error(error, path)
        except FileNotFoundError: raise OSError(errno.ENOENT, "No such file", path)
        return (0x4000 if value.type == 2 else 0x8000, 0, 0, 0, 0, 0, value.size, 0, 0, 0)

    def remove(self, path):
        return self._measured("remove", self._remove, path)

    def _remove(self, path):
        try: self.fs.remove(path)
        except LittleFSError as error: raise _os_error(error, path)
        except FileNotFoundError: raise OSError(errno.ENOENT, "No such file", path)

    def rename(self, source, target):
        return self._measured("rename", self._rename, source, target)

    def _rename(self, source, target):
        try: self.fs.rename(source, target)
        except LittleFSError as error: raise _os_error(error, source)
        except FileNotFoundError: raise OSError(errno.ENOENT, "No such file", source)

    def mkdir(self, path):
        return self._measured("mkdir", self._mkdir, path)

    def _mkdir(self, path):
        try: self.fs.mkdir(path)
        except LittleFSError as error: raise _os_error(error, path)
        except FileNotFoundError: raise OSError(errno.ENOENT, "No such file", path)

    def statvfs(self, path):
        return self._measured("statvfs", self._statvfs, path)

    def _statvfs(self, path):
        used = self.fs.used_block_count
        free = self.blocks - used
        block = self.geometry["block_size"]
        return (block, block, self.blocks, free, free, 0, 0, 0, 0, 255)

    # The inventory epoch of an undo candidate (#21c); not a flash access.
    def urandom(self, size): return _real_os.urandom(size)

    def patches(self):
        return [support.patch_module_global("tracking", "os", self),
                mock.patch.object(pointstore, "os", self),
                mock.patch.object(cfg_store, "os", self),
                mock.patch.object(stakeout, "os", self),
                support.patch_module_global("tracking", "open", self.open, create=True),
                mock.patch.object(pointstore, "open", self.open, create=True),
                mock.patch.object(cfg_store, "open", self.open, create=True),
                mock.patch.object(stakeout, "open", self.open, create=True)] + [
                    patch for module in self.extra_modules for patch in (
                        mock.patch.object(module, "os", self),
                        mock.patch.object(module, "open", self.open, create=True))]

    def __enter__(self):
        self._active = self.patches()
        for patch in self._active: patch.start()
        return self

    def __exit__(self, *args):
        for patch in reversed(self._active): patch.stop()
