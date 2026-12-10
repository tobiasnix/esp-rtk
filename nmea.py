#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Display the GNSS module's NMEA stream directly in the terminal.

The tool pauses the application through Raw REPL and reads UART1. Prefer
``stream.py`` during normal operation; this direct path is intended for cases
where networking or the application itself is unavailable.
"""
import argparse
import sys
import time

from rawrepl import RawRepl

UART_ID, TX, RX, BAUD = 1, 18, 17, 115200
INTERRUPT_SETTLE_S = 0.3  # Let Ctrl-C stop the UART loop before draining and resetting.

UART_READER = (
    "from machine import UART\n"
    "u = UART(%d, %d, tx=%d, rx=%d, timeout=100)\n"
    "buf = b''\n"
    "while True:\n"
    "    if u.any():\n"
    "        buf += u.read()\n"
    "        while b'\\n' in buf:\n"
    "            line, buf = buf.split(b'\\n', 1)\n"
    "            print(line.decode('ascii', 'ignore').strip())\n"
)


def parse_args(argv):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("port", help="serial port, or auto to request discovery")
    parser.add_argument("--raw", action="store_true")
    parser.add_argument("--filter", help="comma-separated sentence types")
    args = parser.parse_args(argv)
    filt = [x.strip().upper() for x in args.filter.split(",")] if args.filter else None
    return args.raw, filt, args.port


def _main(argv=None):
    raw, filt, port = parse_args(sys.argv[1:] if argv is None else argv)

    repl = RawRepl(port)
    buf = b""
    try:
        repl.connect_raw()
        print("--- main.py paused, reading UART%d (TX %d / RX %d, %d Baud) ---"
              % (UART_ID, TX, RX, BAUD), file=sys.stderr)
        print("--- Ctrl-C stops and restarts the application ---", file=sys.stderr)
        repl.start(UART_READER % (UART_ID, BAUD, TX, RX))
        while True:
            data = repl.ser.read(512)
            if not data:
                continue
            if raw:
                sys.stdout.write(data.decode("utf-8", "replace"))
                sys.stdout.flush()
                continue
            buf += data
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                text = line.decode("utf-8", "replace").strip()
                if not text or text.startswith("\x04"):
                    continue
                if filt and not any(text[3:6] == f or text[1:6].endswith(f)
                                    for f in filt):
                    continue
                print(text, flush=True)
    except KeyboardInterrupt:
        print("\n--- stopping and resetting the board ---", file=sys.stderr)
    finally:
        try:
            if repl.ser is not None:
                try:
                    repl.ser.write(b"\x03\x03")  # Interrupt the UART loop before resetting.
                    time.sleep(INTERRUPT_SETTLE_S)
                    repl.drain()
                except Exception:
                    pass
                repl.reset_board()
        finally:
            repl.close()


def main(argv=None):
    try:
        result = _main(argv)
        return 0 if result is None else result
    except (RuntimeError, OSError, ValueError) as exc:
        print("nmea failed: %s" % exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
