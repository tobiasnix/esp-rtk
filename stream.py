#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Authenticated TCP access to the NMEA/$PESPS stream."""
import argparse
import getpass, os, socket, sys
from hostlib import stream_auth

def _main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host", nargs="?", default=os.getenv("ESP_RTK_HOST"))
    parser.add_argument("port", nargs="?", type=int, default=10110)
    args = parser.parse_args(argv)
    host, port = args.host, args.port
    if not host:
        parser.error("Host is required (argument or ESP_RTK_HOST).")
    if not 1 <= port <= 65535:
        parser.error("port must be between 1 and 65535")
    token = os.getenv("ESP_RTK_STREAM_TOKEN") or getpass.getpass("Stream token: ")
    with socket.create_connection((host, port), timeout=10) as connection:
        stream_auth(connection, token)
        while True:
            data = connection.recv(4096)
            if not data: break
            sys.stdout.write(data.decode("ascii", "replace")); sys.stdout.flush()

def main(argv=None):
    try:
        result = _main(argv)
        return 0 if result is None else result
    except (RuntimeError, OSError, ValueError) as exc:
        print("stream failed: %s" % exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
