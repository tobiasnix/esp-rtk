#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Run a resumable synthetic tracking benchmark through USB Raw REPL."""
import argparse
import sys
import json

from rawrepl import with_retry
from hostlib import TRACKING_SET, SYNTHETIC_FIX, cleanup_function, run_benchmark

WDT_TIMEOUT_MS = 3600000  # Long append/checkpoint runs feed this watchdog while working.
OUTPUT_TIMEOUT_S = 7200  # Allow final checkpoint and export after the recording phase.

PREFIX = "scale-benchmark-v15"


def program(points, cleanup, segment_kib=128):
    source = TRACKING_SET + """import gc,os,time,tracking,pointstore,ujson
from machine import WDT
wdt=WDT(0,%d)
p=%r
_tset('SEGMENT_MAX_BYTES',%d*1024)
pointstore.POINT_SEGMENT_BYTES=%d*1024
@CLEANUP@
if %r: clean()
t=tracking.Tracker(p)
_tset('MAX_FEATURES',max(tracking.TARGET_MAX_FEATURES,%d))
if not t.projects:
 t.create_project('Synthetic benchmark');t.start_line('Synthetic line',0)
f=@FIX@
done=t.feature_count();minimum=gc.mem_free();started=time.ticks_ms()
while done<%d:
 f['lon']=10.0+done*.000001;f['lon_e8']=1000000000+done*100;t.add_vertex(f,source='automatic');done+=1
 if done%%25==0: gc.collect();minimum=min(minimum,gc.mem_free());wdt.feed()
append_ms=time.ticks_diff(time.ticks_ms(),started);started=time.ticks_ms();t.compact();checkpoint_ms=time.ticks_diff(time.ticks_ms(),started)
started=time.ticks_ms();r=tracking.Tracker(p);start_ms=time.ticks_diff(time.ticks_ms(),started);started=time.ticks_ms();export_bytes=sum(len(x) for x in r.iter_backup_ndjson());export_ms=time.ticks_diff(time.ticks_ms(),started)
s=os.statvfs('/');print(ujson.dumps({'points':done,'append_total_ms':append_ms,
 'max_append_ms':t.max_append_ms,'checkpoint_ms':checkpoint_ms,'start_ms':start_ms,
 'export_ms':export_ms,'export_bytes':export_bytes,'heap_min':minimum,
 'heap_after':gc.mem_free(),'flash_free':s[0]*s[3],
 'append_profile_us':t.append_profile()}))
r.point_store.close();t.point_store.close()
if %r: clean()
""" % (WDT_TIMEOUT_MS, PREFIX, segment_kib, segment_kib, cleanup, points, points, cleanup)
    return source.replace("@CLEANUP@", cleanup_function().rstrip()).replace("@FIX@", SYNTHETIC_FIX)


def _main():
    parser = argparse.ArgumentParser()
    parser.add_argument("points", type=int,
                        help="synthetic point target (500 profiles quickly; 5000+ are hardware gates)")
    parser.add_argument("--port", required=True, help="serial port, or auto")
    parser.add_argument("--keep-data", action="store_true")
    parser.add_argument("--segment-kib", type=int, choices=(32, 64, 128, 256),
                        default=128)
    args = parser.parse_args()
    if args.points < 1 or args.points > 50000:
        parser.error("points must be between 1 and 50000")
    result = run_benchmark(program(args.points, not args.keep_data, args.segment_kib),
        port=args.port, prefix=PREFIX, keep_data=args.keep_data, timeout=OUTPUT_TIMEOUT_S,
        wdt_timeout_ms=WDT_TIMEOUT_MS, name="tracking benchmark", runner=with_retry)
    print(json.dumps(result, sort_keys=True))


def main():
    try:
        result = _main()
        return 0 if result is None else result
    except (RuntimeError, OSError, ValueError, IndexError) as exc:
        print("device_tracking_benchmark failed: %s" % exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
