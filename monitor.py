#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Read serial device output without interrupting the application.

Usage: python3 monitor.py [PORT] [--raw] [--no-ts]

Without PORT, rediscover the preferred USB board after disconnects. An explicit
port is retained across reconnects. Output has timestamps unless --no-ts is set;
--raw preserves incoming text. Press Ctrl-C to stop."""
import argparse
import sys
import time
import os
import serial
from espport import find_ports, require_device_access

PORT = None
TS = True
RAW = False
PORT_POLL_S = 0.3  # USB CDC re-enumeration usually takes one or two seconds.
RECONNECT_DELAY_S = 1  # Avoid a busy loop while a disconnected port settles.


def stamp():
    t = time.localtime()
    return "%02d:%02d:%02d " % (t[3], t[4], t[5])

def wait_for_port(explicit=None):
    """Wait for an explicit path unchanged, or rediscover the preferred board."""
    shown = False
    while True:
        require_device_access()
        if explicit and explicit != "auto":
            if os.path.exists(explicit):
                return explicit
        else:
            found = find_ports()
            if found:
                return found[0][1]
        if not shown:
            print("--- waiting for the board ---", file=sys.stderr, flush=True)
            shown = True
        time.sleep(PORT_POLL_S)


def _main(argv=None):
    global PORT, TS, RAW
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("port", nargs="?", help="serial port (default: auto discovery)")
    parser.add_argument("--raw", action="store_true")
    parser.add_argument("--no-ts", action="store_true")
    args = parser.parse_args(argv)
    TS, RAW = not args.no_ts, args.raw
    PORT = args.port or "auto"
    print("--- monitoring %s, press Ctrl-C to stop ---" % PORT, file=sys.stderr, flush=True)
    buf = b""
    while True:
        ser = None
        try:
            PORT = wait_for_port(args.port)
            require_device_access()
            ser = serial.Serial(PORT, 115200, timeout=0.5)
            print("%s--- connected ---" % (stamp() if TS else ""), file=sys.stderr, flush=True)
            while True:
                data = ser.read(512)
                if not data:
                    continue
                if RAW:
                    sys.stdout.write(data.decode("utf-8", "replace"))
                    sys.stdout.flush()
                    continue
                buf += data
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    text = line.decode("utf-8", "replace").rstrip("\r")
                    print((stamp() if TS else "") + text, flush=True)
        except KeyboardInterrupt:
            print("\n--- stopped ---", file=sys.stderr)
            return
        except (OSError, serial.SerialException) as e:
            print("%s--- connection lost (%s), reconnecting ---"
                  % (stamp() if TS else "", e), file=sys.stderr, flush=True)
            buf = b""
            time.sleep(RECONNECT_DELAY_S)
        finally:
            if ser is not None:
                try:
                    ser.close()
                except (OSError, serial.SerialException):
                    pass


def main(argv=None):
    try:
        result = _main(argv)
        return 0 if result is None else result
    except (RuntimeError, ValueError) as exc:
        print("monitor failed: %s" % exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
