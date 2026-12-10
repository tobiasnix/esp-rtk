#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Shows the protected device status; sign-in with the device code."""
import argparse
import json
import sys
import time
from hostlib import WifiControl

def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host", nargs="?", default="192.168.4.1")
    parser.add_argument("interval", nargs="?", type=float, default=1.0)
    parser.add_argument("--device-code")
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    if args.interval <= 0:
        parser.error("interval must be positive")
    interval = args.interval
    client = None
    while True:
        success = False
        try:
            if client is None:
                client = WifiControl(args.host, code=args.device_code, timeout=5)
            data = client.json("/status")
            if args.json: print(json.dumps(data, indent=2), flush=True)
            else:
                fix, system = data["fix"], data["system"]
                print("%s %-12s sats=%s hdop=%s corr=%ss station=%s %s/%s alt=%s age=%ss RAM=%s IP=%s" %
                    (time.strftime("%H:%M:%S"), fix.get("fix_status_text", "?"), fix.get("sats", "?"),
                     fix.get("hdop", "?"), fix.get("correction_age_sec", "-"), fix.get("station_id") or "-",
                     fix.get("lat", "-"), fix.get("lon", "-"), fix.get("alt", "?"),
                     data.get("fix_age_sec", "?"), system.get("ram_free_bytes", "?"), system.get("ip", "?")), flush=True)
            success = True
        except KeyboardInterrupt:
            return 0
        except Exception as error:
            print("%s is unreachable (%s: %s)" %
                  (time.strftime("%H:%M:%S"), type(error).__name__, error), file=sys.stderr, flush=True)
        if args.once: return 0 if success else 1
        time.sleep(interval)

if __name__ == "__main__": sys.exit(main())
