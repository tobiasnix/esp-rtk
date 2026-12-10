#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Execute Python code on the board through USB raw REPL.

Usage: python3 mpexec.py CODE PORT [--timeout SEC] [--keep]
       python3 mpexec.py CODE PORT --nowait

PORT is required; auto explicitly requests discovery. Normal execution waits
for output and restarts the application. --keep leaves it paused until the
watchdog resets it. --nowait submits reset/bootloader commands without waiting
and cannot be combined with --keep or --timeout."""
import argparse
import sys
import time

from rawrepl import RawRepl, with_retry

OUTPUT_TIMEOUT_S = 15  # Default deadline for short interactive commands.
CONNECTION_ATTEMPTS = 3  # Consecutive commands may arrive while the board reboots.
SUBMISSION_SETTLE_S = 0.5  # Give reset/bootloader commands time to consume their input before close.


def _main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("code")
    parser.add_argument("port", help="serial port, or auto to request discovery")
    parser.add_argument("--nowait", action="store_true")
    parser.add_argument("--timeout", type=float)
    parser.add_argument("--keep", action="store_true")
    args = parser.parse_args(argv)
    if args.nowait and (args.timeout is not None or args.keep):
        parser.error("--nowait cannot be combined with --timeout or --keep")
    if args.timeout is not None and args.timeout <= 0:
        parser.error("--timeout must be positive")
    code, port, nowait = args.code, args.port, args.nowait

    if nowait:
        def operation(repl):
            repl.send_nowait(code)
            time.sleep(SUBMISSION_SETTLE_S)
            print("submitted (--nowait): %s" % code.replace("\n", " "))
        # No leave_raw after that - the board is gone anyway.
        repl = None
        try:
            repl = RawRepl(port)
            repl.connect_raw()
            operation(repl)
        finally:
            if repl:
                repl.close()
        return

    timeout = args.timeout if args.timeout is not None else OUTPUT_TIMEOUT_S

    # A consecutive tool invocation can overlap the board's restart.
    # Retry transport failures while it returns to the raw REPL.
    output = with_retry(lambda r: r.ex(code, timeout), port=port,
                         attempts=CONNECTION_ATTEMPTS, name="mpexec",
                         restart=not args.keep)
    sys.stdout.write(output.decode("utf-8", "replace"))


def main(argv=None):
    try:
        result = _main(argv)
        return 0 if result is None else result
    except (RuntimeError, OSError, ValueError) as exc:
        print("mpexec failed: %s" % exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
