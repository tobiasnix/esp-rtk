#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Synthetic one-Hz device benchmark including event-loop responsiveness."""
import sys
import argparse
import json

from rawrepl import with_retry
from hostlib import TRACKING_SET, SYNTHETIC_FIX, cleanup_function, run_benchmark

WDT_TIMEOUT_MS = 3600000  # Long append/checkpoint runs feed this watchdog while working.
OUTPUT_MARGIN_S = 600  # One-Hz runs need time for checkpoint/export after the final point.

PREFIX = "realtime-benchmark-v15"


def program(points, cleanup):
    source = TRACKING_SET + """import gc,os,time,ujson,uasyncio as asyncio,tracking
from machine import WDT
wdt=WDT(0,%d);p=%r
@CLEANUP@
if %r:clean()
t=tracking.Tracker(p);_tset('MAX_FEATURES',tracking.TARGET_MAX_FEATURES)
t.create_project('Synthetic realtime benchmark');t.start_line('Synthetic line',0)
f=@FIX@
lat=[];lag=[];running=True;minimum=gc.mem_free()
async def heartbeat():
 global minimum
 due=time.ticks_add(time.ticks_ms(),100)
 while running:
  await asyncio.sleep_ms(100);now=time.ticks_ms();lag.append(max(0,time.ticks_diff(now,due)));due=time.ticks_add(now,100);minimum=min(minimum,gc.mem_free());wdt.feed()
async def record():
 global running
 due=time.ticks_ms()
 for n in range(%d):
  f['lon']=10.0+n*.000001;f['lon_e8']=1000000000+n*100;started=time.ticks_ms();t.add_vertex(f,source='automatic');lat.append(max(0,time.ticks_diff(time.ticks_ms(),started)))
  due=time.ticks_add(due,1000);await asyncio.sleep_ms(max(0,time.ticks_diff(due,time.ticks_ms())))
 running=False
async def main():
 h=asyncio.create_task(heartbeat());await record();await h;started=time.ticks_ms();await t.compact_async();return time.ticks_diff(time.ticks_ms(),started)
checkpoint_ms=asyncio.run(main());lat.sort();lag.sort();s=os.statvfs('/')
def pct(v,n):return v[min(len(v)-1,(len(v)*n)//100)] if v else 0
print(ujson.dumps({'points':t.feature_count(),'append_p50_ms':pct(lat,50),'append_p95_ms':pct(lat,95),'append_p99_ms':pct(lat,99),'append_max_ms':max(lat) if lat else 0,'loop_lag_p99_ms':pct(lag,99),'loop_lag_max_ms':max(lag) if lag else 0,'checkpoint_ms':checkpoint_ms,'heap_min':minimum,'heap_after':gc.mem_free(),'flash_free':s[0]*s[3],'append_profile_us':t.append_profile()}))
t.point_store.close()
if %r:clean()
""" % (WDT_TIMEOUT_MS, PREFIX, cleanup, points, cleanup)
    return source.replace("@CLEANUP@", cleanup_function().rstrip()).replace("@FIX@", SYNTHETIC_FIX)


def _main():
    parser = argparse.ArgumentParser()
    parser.add_argument("points", type=int, choices=(60, 300, 600))
    parser.add_argument("--port", required=True, help="serial port, or auto")
    parser.add_argument("--keep-data", action="store_true")
    args = parser.parse_args()
    cleanup = not args.keep_data
    result = run_benchmark(program(args.points, cleanup), port=args.port, prefix=PREFIX,
        keep_data=args.keep_data, timeout=args.points + OUTPUT_MARGIN_S,
        wdt_timeout_ms=WDT_TIMEOUT_MS, name="one-Hz tracking benchmark",
        cleanup_name="realtime benchmark cleanup", runner=with_retry)
    print(json.dumps(result, sort_keys=True))


def main():
    try:
        result = _main()
        return 0 if result is None else result
    except (RuntimeError, OSError, ValueError, IndexError) as exc:
        print("device_tracking_realtime_benchmark failed: %s" % exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
