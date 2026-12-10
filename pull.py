#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Back up a MicroPython board through Raw REPL, then restart the application.

Usage: python3 pull.py PORT [TARGET] [--keep]
PORT may be auto to request discovery. The default target is backup/ beside
this script. --keep leaves the application stopped until the watchdog resets it.
"""
import argparse
import base64
import os
import sys
import tempfile

from rawrepl import DeviceError, with_retry

# Feed this same watchdog during each chunk so large USB backups can run longer
# than one deadline without leaving an abandoned REPL alive indefinitely.
PULL_WDT_TIMEOUT_MS = 600000
PULL_ATTEMPTS = 6  # A large backup can cross several USB re-enumerations.

BOARD_HELPERS = (
    "import os, ubinascii as _b\nfrom machine import WDT as _WDT\n"
    "_pull_wdt=_WDT(0,%d)\n_f=None\n"
    "def _op(p):\n global _f\n _f=open(p,'rb')\n"
    "def _rd():\n _pull_wdt.feed()\n return _b.b2a_base64(_f.read(16384)).decode()\n"
) % PULL_WDT_TIMEOUT_MS

LIST_FILES = (
    "def _w(p):\n"
    " for e in os.ilistdir(p if p else '/'):\n"
    "  n=e[0]; t=e[1]; f=(p+'/'+n) if p else n\n"
    "  if t & 0x4000:\n   _w(f)\n  else:\n   print(f,os.stat(f)[6],sep='\\t')\n"
    "_w('')\n"
)


def default_destination():
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "backup")


def pull(repl, dest):
    repl.ex(BOARD_HELPERS)
    listing = repl.ex(LIST_FILES).decode()
    files = []
    for raw in listing.replace("\r", "").split("\n"):
        if not raw.strip():
            continue
        name, size = raw.rsplit("\t", 1)
        if os.path.isabs(name) or ".." in name.split("/") or int(size) < 0:
            raise DeviceError("Invalid backup listing: %r" % raw)
        files.append((name, int(size)))
    print("%d files found" % len(files))
    for name, expected_size in files:
        local = os.path.join(dest, name)
        os.makedirs(os.path.dirname(local) or ".", exist_ok=True)
        # Always read from the board: equal size is no evidence that an old backup
        # contains the current bytes. Publish only a complete, validated download.
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(dir=os.path.dirname(local), delete=False) as target:
                temporary = target.name
                repl.ex("_op(%r)" % name)
                received = 0
                try:
                    while True:
                        encoded = repl.ex("print(_rd(),end='')").strip()
                        if not encoded:
                            break
                        chunk = base64.b64decode(encoded, validate=True)
                        received += len(chunk)
                        if received > expected_size:
                            raise DeviceError("Backup size mismatch for %s: expected %d, received at least %d"
                                              % (name, expected_size, received))
                        target.write(chunk)
                finally:
                    repl.ex("_f.close()")
                if received != expected_size:
                    raise DeviceError("Backup size mismatch for %s: expected %d, received %d"
                                      % (name, expected_size, received))
            os.replace(temporary, local)
            temporary = None
        finally:
            if temporary:
                os.unlink(temporary)
        print("  %-30s %d bytes" % (name, received))
    return len(files)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("port", help="serial port, or auto to request discovery")
    parser.add_argument("target", nargs="?", default=default_destination())
    parser.add_argument("--keep", action="store_true")
    args = parser.parse_args(argv)
    try:
        with_retry(lambda r: pull(r, args.target), port=args.port, attempts=PULL_ATTEMPTS, name="pull",
                   restart=not args.keep, wdt_timeout_ms=PULL_WDT_TIMEOUT_MS)
    except (RuntimeError, OSError, ValueError) as exc:
        print("pull failed: %s" % exc, file=sys.stderr)
        return 1
    print("Complete -> %s/" % args.target)
    return 0


if __name__ == "__main__":
    sys.exit(main())
