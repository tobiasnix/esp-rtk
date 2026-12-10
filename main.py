# SPDX-License-Identifier: AGPL-3.0-only
"""Entry point: watchdog, GC, supervision and task start. MicroPython runs this file at launch. It deliberately holds little logic of its own - it lies in cfg, state, net, web, ble and gnss.
"""


def _move_stakeout_root(old="stakeout", new="stakeout.sets"):
    """Move the stakeout folder of an older firmware to its new name.

    It runs before the first import: MicroPython imports a folder "stakeout" before
    stakeout.py (see stakeout.DEFAULT_ROOT, which new equals), so the old folder
    would replace the module and stop the start. It never deletes or merges:
    when new exists too, old goes to the first free old + ".conflict-<n>"
    (n = 1..9) for inspection by hand, so the start proceeds with new. A file
    named old is no folder of sets and stays. cfg is imported only to log.
    """
    import os
    try:
        if not os.stat(old)[0] & 0x4000:
            return
    except OSError:
        return
    target, sev = new, "INFO"
    try:
        os.stat(new)
        target = None
        for n in range(1, 10):
            name = "%s.conflict-%d" % (old, n)
            try:
                os.stat(name)
            except OSError:
                target, sev = name, "WARN"
                break
    except OSError:
        pass
    if target is None:
        sev, text = "ERROR", "Both %s/ and %s/ exist and no conflict name is free." % (old, new)
    else:
        try:
            os.rename(old, target)
            text = ("Stakeout sets moved from %s/ to %s/." % (old, new) if sev == "INFO" else
                    "%s/ exists; the old %s/ was moved to %s/ unchanged." % (new, old, target))
        except OSError as exc:
            sev, text = "ERROR", "Stakeout folder %s/ could not be moved: %s" % (old, exc)
    try:
        from cfg import log
        log(sev, "SYS", text)
    except Exception:
        print(sev, text)


_move_stakeout_root()
del _move_stakeout_root

import gc
import machine
import micropython
import time
import uasyncio as asyncio
from machine import Pin, WDT

# Buffer for exceptions from IRQ contexts (BLE). Without it, the error message is lost
# if it is no longer possible to allocate in the IRQ.
try:
    micropython.alloc_emergency_exception_buf(128)
except AttributeError:
    pass

from ble import BLEManager
import cfg
from cfg import (CONFIG, FACTORY_RESET_HOLD_MS, FACTORY_RESET_PIN,
                 FACTORY_RESET_WINDOW_MS, SAFE_MODE_UPTIME_SEC,
                 SETUP_MODE_HOLD_MS,
                 bump_boot_count, save_flight_recorder, previous_flight_recorder,
                 log, log_boot, mark_planned_reset, reset_boot_count,
                 reset_cause_name, safe_mode_active, button_held,
                 factory_reset, set_task_reloader)
from fanout import NmeaSenderTask, nmea_tcp_task
from fsutil import STORAGE_STEP
from field_diagnostics import recorder as field_recorder
from esptel import EspTelemetryTask
from discovery import discovery_task
from gnss import GNSSHandler, StatusLED
from net import NetworkManager, NtripClient
from state import (SimpleQueue, _instances, app, shutdown_event,
                   stale_heartbeat, supervise)
from tracking import tracker
import events
import stakeout
import stakeout_session
from web import http_server_task, recording_active, ui_live_snapshot


async def prepare_parallel_benchmark(production_tracker):
    """Load the optional benchmark only when a control file may exist."""
    import os
    for path in ("parallel-benchmark.json", "parallel-benchmark.json.tmp",
                 "parallel-benchmark.json.previous"):
        try:
            os.stat(path)
        except OSError as error:
            if error.args and error.args[0] == 2:
                continue
            # A stat failure cannot prove absence. Keep load_config's existing
            # recovery and diagnostic behavior for unreadable candidates.
        break
    else:
        return None, None
    from parallel_benchmark import prepare_async
    return await prepare_async(production_tracker)


# ---------------------------------------------------------------------------
# CENTRAL TASKS
# ---------------------------------------------------------------------------

async def watchdog_task():
    if not CONFIG.get("wdt_enabled", True):
        log("INFO", "SYS", "Watchdog disabled by configuration (development mode).")
        while not shutdown_event.is_set():
            app.stats["uptime_sec"] = app.uptime_seconds()
            await asyncio.sleep(2)
        return

    # NOTE: The ESP32-WDT is NOT switched off after activation. After shutdown_event,
    # the feeder stops -> hard reset within wdt_timeout. /save reboot is wanted
    # (machine.reset comes before anyway); Ctrl-C is unavoidable.
    wdt = WDT(timeout=CONFIG["wdt_timeout"])
    timeout_sec = CONFIG.get("heartbeat_timeout_sec", 60)
    log("INFO", "SYS", "Watchdog enabled (Heartbeat-Grenze %ss)." % timeout_sec)
    gemeldet = None
    while not shutdown_event.is_set():
        uptime = app.uptime_seconds()
        app.stats["uptime_sec"] = uptime

        # The start is considered successful after sufficient running time - only then the
        # boot counter clears its pending crash suspicion.
        if uptime > SAFE_MODE_UPTIME_SEC and app.stats["boot_count"]:
            reset_boot_count()
            app.stats["boot_count"] = 0

        # Only feed when all tasks give signs of life, otherwise the WDT runs out and
        # the device restarts - with documented cause.
        stalled_task = (stale_heartbeat(timeout_sec)
                        if timeout_sec and not app.maintenance_reason else None)
        if stalled_task is None:
            wdt.feed()
            gemeldet = None
        elif stalled_task != gemeldet:
            gemeldet = stalled_task
            log("ERROR", "SYS", "Task '%s' without a heartbeat for >%ss - "
                         "the watchdog will reset the device."
                % (stalled_task, timeout_sec))
            app.log_error("WATCHDOG", "Task '%s' is stalled." % stalled_task)

        await asyncio.sleep(2)
    log("INFO", "SYS", "Watchdog task stopped (WDT remains active until reset).")

async def gc_task():
    log("INFO", "SYS", "GC task started.")
    profile = app.stats.get("periodic_gc")
    if profile is None:
        profile = {"count": 0, "last_ms": None, "max_ms": 0,
                   "free_before": None, "free_after": None,
                   "at_uptime_sec": None}
        app.stats["periodic_gc"] = profile
    while not shutdown_event.is_set():
        await asyncio.sleep(CONFIG["gc_interval_ms"] / 1000)
        app.beat("gc")
        free_before = gc.mem_free()
        started = time.ticks_ms()
        gc.collect()
        elapsed = max(0, time.ticks_diff(time.ticks_ms(), started))
        free_after = gc.mem_free()
        profile["count"] += 1
        profile["last_ms"] = elapsed
        profile["max_ms"] = max(profile["max_ms"], elapsed)
        profile["free_before"] = free_before
        profile["free_after"] = free_after
        profile["at_uptime_sec"] = app.uptime_seconds()
        log("DEBUG", "GC", "Free RAM: %d Bytes" % free_after)
    log("INFO", "SYS", "GC task stopped.")

LOOP_LAG_TICK_MS = 100
LAG_STEP_MIN_MS = 1000

async def loop_lag_task():
    """Measure event-loop lag: how far a 100 ms sleep overshoots its tick.

    Reports the overshoot to app.note_loop_lag() (stats loop_lag_ms/loop_lag_max_ms and
    the field recorder's per-sample window). A stall is attributed to the sample in
    which the ticker first runs after it. No heartbeat, no log, no allocation per tick.
    """
    step = STORAGE_STEP
    last = time.ticks_ms()
    while not shutdown_event.is_set():
        await asyncio.sleep_ms(LOOP_LAG_TICK_MS)
        now = time.ticks_ms()
        lag = time.ticks_diff(now, last) - LOOP_LAG_TICK_MS
        app.note_loop_lag(lag)
        if lag > LAG_STEP_MIN_MS:
            # The storage leaf steps that ran since the previous tick (#41 D21).
            app.note_lag_step(step, lag)
        step[0] = None; step[1] = step[2] = step[3] = 0
        last = now

# ---------------------------------------------------------------------------
# GRACEFUL SHUTDOWN TASK
# ---------------------------------------------------------------------------

async def shutdown_handler(ble_mgr, gnss):
    await shutdown_event.wait()
    log("INFO", "SYS", "Asynchronous shutdown initiated; waiting for tasks...")

    await asyncio.sleep_ms(500)

    # 1. Disable BLE
    try:
        ble_mgr.ble.active(False)
        log("INFO", "SYS", "BLE disabled.")
    except Exception as e:
        log("ERROR", "SYS", "BLE shutdown failed: %s" % e)

    # 2. UART schliessen
    try:
        gnss.uart.deinit()
        log("INFO", "SYS", "GNSS UART closed.")
    except Exception as e:
        log("ERROR", "SYS", "UART deinitialization failed: %s" % e)

    log("INFO", "SYS", "Cleanup complete; stopping event loop.")

async def check_access_button():
    """BOOT key: hold for setup, hold for factory reset. The key is scanned FIRST once: if it is not pressed, the function returns immediately. Only then a normal start costs not a second extra - is serviced only when someone actually presses. Operation: press RST, then immediately press BOOT and hold. If you hold BOOT when the voltage is applied, the chip starts in the ROM bootloader and this code does not run in the first place.
    """
    try:
        button = Pin(FACTORY_RESET_PIN, Pin.IN, Pin.PULL_UP)
    except Exception as e:
        log("DEBUG", "SYS", "Could not read BOOT button: %s" % e)
        return False

    if button.value() != 0:
        return False                        # Not printed, no stay

    log("WARN", "SYS", "BOOT pressed: %.1f s for setup, %.1f s for reset."
        % (SETUP_MODE_HOLD_MS / 1000, FACTORY_RESET_HOLD_MS / 1000))
    values = [0]
    for _ in range(FACTORY_RESET_WINDOW_MS // 100):
        await asyncio.sleep_ms(100)
        values.append(button.value())
        if button_held(values, FACTORY_RESET_HOLD_MS // 100):
            factory_reset()
            return "reset"
        if button.value() != 0:
            break
    if button_held(values, SETUP_MODE_HOLD_MS // 100):
        log("INFO", "SYS", "Setup mode requested with BOOT button.")
        return "setup"
    log("INFO", "SYS", "BOOT released too early; no action.")
    return None


async def tracking_startup_task():
    """Recover cooperatively while access, GNSS and correction tasks run."""
    # Before any file access: a retry ends a running raw store export (#138 D8, R-70).
    tracker.load_attempts += 1
    tracker.final_load_failure = 0
    started = time.ticks_ms()
    app.stats["tracking_startup"] = {"state": "loading"}
    try:
        # Project deletions a restart interrupted are settled before the
        # survey counts as loaded.
        await tracker.initialize_async(stakeout.store.reconcile_deletions,
                                       stakeout.store.root_names)
        # Keep mutations unavailable across benchmark service windows, just as
        # they were during the former synchronous startup tail.
        tracker._loaded = False
        parallel_tracker, parallel_config = await prepare_parallel_benchmark(tracker)
        # The boot's first statvfs, before captures are accepted (#41 F4).
        await tracker.warm_flash_sample_async()
        tracker._loaded = True
    except Exception as error:
        # Keep access available, but do not expose a partly recovered survey.
        tracker._loaded = False
        # A specific code where the tracker knows the case (a restore that
        # stops every start-up), so /status names it without the log; else the
        # cause of the first failing load step (#134 D2). Nothing is persisted:
        # the next boot retries.
        reason = tracker.startup_error or {"code": "survey_recovery_failed",
                                           "cause": tracker.load_cause(error),
                                           "message": str(error)}
        app.stats["tracking_startup"] = dict(reason, state="error")
        log("ERROR", "TRACK", "Survey recovery failed: %s" % error)
        # Final from here on: the raw store export is offered (#138 D8, R-70).
        tracker.final_load_failure = tracker.load_attempts
        while not shutdown_event.is_set():
            app.beat("tracking")
            await asyncio.sleep(1)
        tracker.final_load_failure = 0
        return
    elapsed = time.ticks_diff(time.ticks_ms(), started)
    # yield_ms: the load's loop turns (#134 D1), in /status only like the cause.
    app.stats["tracking_startup"] = {"state": "ready", "duration_ms": elapsed,
                                     "yield_ms": tracker.load_yield_ms}
    # Interrupted restores and unreferenced point-store files repaired at boot.
    app.stats["storage_recovery"] = dict(tracker.storage_recovery)
    log("INFO", "TRACK", "Survey storage ready: %d points in %d ms." %
        (tracker.feature_count(), elapsed))
    tasks = [asyncio.create_task(tracker.run_worker())]
    if parallel_tracker is not None:
        from parallel_benchmark import producer as parallel_producer
        _instances["parallel_tracker"] = parallel_tracker
        tasks.extend([
            asyncio.create_task(supervise("parallel_tracking", parallel_tracker.run_worker)),
            asyncio.create_task(supervise("parallel_benchmark",
                               lambda: parallel_producer(parallel_tracker, parallel_config))),
        ])
    await asyncio.gather(*tasks)


async def main():
    reason_code = machine.reset_cause()
    reason = reset_cause_name(reason_code)
    boots = bump_boot_count(reason_code)
    # Five boots in a row that ended in a storage restart (#138 2a, RTC slot) also
    # mean safe mode, even when the boot counter could not be written.
    safe = safe_mode_active(boots) or cfg.storage_reset_streak() >= cfg.SAFE_MODE_BOOTS
    app.stats["boot_count"] = boots
    app.stats["reset_cause"] = reason
    app.stats["safe_mode"] = safe
    app.stats["tracking_startup"] = {"state": "error" if safe else "loading"}

    print("\n==============================================")
    print("=== %s ===" % CONFIG["version"])
    print("==============================================")
    # The entry into any troubleshooting after a field failure: without this
    # information, you never know whether the watchdog, a panic reset or someone on the
    # plug has restarted the device.
    #
    # On USB, however, the line is often lost - the native CDC re-enumerates at the
    # reset and is not there yet when it is printed here, so the same is in the
    # persistent error log and under /status.
    summary = ("Start: cause %s, failed boots %d%s"
               % (reason, boots, ", SAFE MODE" if safe else ""))
    log("INFO", "SYS", summary)
    log_boot(summary + " | " + CONFIG["version"])

    # The previous boot ended in a storage restart: a survey writer failed and the
    # device reset itself without writing through that writer again (#138 2a).
    record = cfg.storage_reset_previous()
    if record is not None:
        op, errno, streak = record
        names = ("", "point_write", "point_flush", "point_close", "journal_write",
                 "journal_flush", "journal_close", "rewrite_publication", "", "", "",
                 "restore_commit", "reactivation_commit")
        name = (names[op] if 0 < op < len(names) else "") or "op_%d" % op
        app.stats["storage_reset"] = {"op": name, "errno": errno, "streak": streak}
        log("ERROR", "FS", "Restarted after a storage error: %s, errno %d." % (name, errno))
        app.log_error("STORAGE", "The device restarted because the flash was full. Free space "
                      "(Diagnostics, delete recordings) and check the last point." if errno == 28
                      else "The device restarted after a storage error (%s). Check the last "
                      "point." % name)
    # Production wiring of the write fence: the survey writers restart the device.
    tracker.set_storage_trip(cfg.storage_trip)

    # Above all else: did someone print the BOOT button?
    button_action = await check_access_button()
    if button_action == "reset":
        log("WARN", "SYS", "Restarting after factory reset.")
        mark_planned_reset()
        await asyncio.sleep(1)
        machine.reset()
    elif button_action == "setup":
        app.stats["force_setup"] = True

    # If the last reset looked like a crash (watchdog, panic - not plugging in or a
    # self-dissolved restart), then back up the history from the RTC memory once into
    # the flash. The RTC memory survives the reset, but no power failure; so the
    # incident remains traceable even if someone later pulls the plug.
    if boots > 0 and previous_flight_recorder():
        log("WARN", "SYS", "Previous boot appears to have crashed; saving the "
                           "preceding flight recorder to the error log.")
        save_flight_recorder()

    # Recording must resume before the first network connection attempt.
    try:
        field_recorder.initialize()
        _instances["field_diagnostics"] = field_recorder
    except (OSError, ValueError) as error:
        log("ERROR", "DIAG", "Field recorder initialization failed: %s" % error)
    # Line pauses and resumes and the tracking sample block reach the field log
    # (#126) without tracking importing the recorder.
    tracker.on_event = field_recorder.event
    _instances["tracking"] = tracker

    # net.py asks this before a Wi-Fi scan or NTP; registered for safe mode as well.
    app.set_recording_probe(recording_active)
    app.set_fix_listener(stakeout_session.session.on_fix)

    if safe:
        # The device couldn't go beyond SAFE_MODE_UPTIME_SEC.
        log("ERROR", "SYS", "Safe mode: %d consecutive boots did not reach %ds uptime. "
                     "NTRIP, BLE, and GNSS remain disabled."
            % (boots, SAFE_MODE_UPTIME_SEC))
        app.log_error("SYS", "Safe mode after %d boot attempts." % boots)
        gc.collect()
        network_manager = NetworkManager()
        # Registered as in normal operation: the Wi-Fi scan is needed most in safe mode.
        _instances["network"] = network_manager
        tasks = [
            asyncio.create_task(supervise("field_diagnostics", field_recorder.run)),
            asyncio.create_task(supervise("watchdog", watchdog_task)),
            asyncio.create_task(supervise("gc", gc_task)),
            asyncio.create_task(supervise("loop_lag", loop_lag_task)),  # diagnostics only, not in WATCHED_TASKS
            asyncio.create_task(supervise("network", network_manager.run)),
            asyncio.create_task(supervise("http", http_server_task)),
            asyncio.create_task(supervise("sse", lambda: events.hub.run(lambda now: ui_live_snapshot(now, sse=True), app.fix_version))),  # not in WATCHED_TASKS
            asyncio.create_task(supervise("discovery", discovery_task)),
        ]
        await asyncio.gather(*tasks)
        return

    # Survey files are opened by the cooperative startup task after access starts.
    nmea_queue = SimpleQueue(maxsize=CONFIG["nmea_queue_size"])

    # Initialization order is critical: WLAN first, then BLE.
    # Radio startup was measured at about 42 KB for Wi-Fi and 62 KB for BLE.
    # Starting BLE first has caused "OSError: WiFi Out of Memory" during Wi-Fi
    # startup. Initialize Wi-Fi first to avoid that observed memory pressure.
    gc.collect()
    network_manager = NetworkManager()
    _instances["network"] = network_manager
    gc.collect()

    ble_mgr = BLEManager((app.identity or {}).get("ble_name"))
    gnss = GNSSHandler(nmea_queue)
    _instances["ble"] = ble_mgr
    _instances["gnss"] = gnss

    # Write accesses to the BLE-RX characteristic go to the receiver as a verified
    # command, and without this assignment, RX is ineffective.
    ble_mgr.command_sink = gnss.tx.submit

    ntrip = NtripClient(gnss.tx)
    _instances["ntrip"] = ntrip
    # A saved caster change reaches the running client without a restart (#23).
    set_task_reloader(ntrip.reload)
    ble_sender = NmeaSenderTask(ble_mgr, nmea_queue)
    telemetry = EspTelemetryTask(nmea_queue, ntrip)

    # supervise() gets factories so a restarted task receives a fresh coroutine.
    # It contains task exceptions so one failure does not end the whole program.
    tasks = [
        asyncio.create_task(supervise("field_diagnostics", field_recorder.run)),
        asyncio.create_task(shutdown_handler(ble_mgr, gnss)),
        asyncio.create_task(supervise("watchdog", watchdog_task)),
        asyncio.create_task(supervise("gc", gc_task)),
        asyncio.create_task(supervise("loop_lag", loop_lag_task)),  # diagnostics only, not in WATCHED_TASKS
        asyncio.create_task(supervise("led", StatusLED().run)),
        asyncio.create_task(supervise("network", network_manager.run)),
        asyncio.create_task(supervise("ntrip", ntrip.run)),
        asyncio.create_task(supervise("http", http_server_task)),
        asyncio.create_task(supervise("sse", lambda: events.hub.run(lambda now: ui_live_snapshot(now, sse=True), app.fix_version))),  # not in WATCHED_TASKS
        asyncio.create_task(supervise("discovery", discovery_task)),
        asyncio.create_task(supervise("gnss", gnss.run)),
        asyncio.create_task(supervise("ble", ble_sender.run)),
        asyncio.create_task(supervise("ble_output", ble_sender.run_ble)),
        asyncio.create_task(supervise("tcp_output", ble_sender.run_tcp)),
        asyncio.create_task(supervise("ble_events", ble_mgr.event_task)),
        asyncio.create_task(supervise("nmea_tcp", nmea_tcp_task)),
        asyncio.create_task(supervise("telemetry", telemetry.run)),
        asyncio.create_task(supervise("tracking", tracking_startup_task)),
    ]

    await asyncio.gather(*tasks)


# The guard keeps the file importable under CPython (tests/), without changing the
# behavior on the board: MicroPython executes main.py as __main__, so the block runs
# there as before.
if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        log("INFO", "SYS", "Interrupted by user (Ctrl-C). performing hard shutdown...")

        try:
            if "gnss" in _instances:
                _instances["gnss"].uart.deinit()
                log("INFO", "SYS", "GNSS UART closed manually (Hard Shutdown).")
        except Exception:
            pass

        try:
            if "ble" in _instances:
                _instances["ble"].ble.active(False)
                log("INFO", "SYS", "BLE disabled manually (Hard Shutdown).")
        except Exception:
            pass

    finally:
        asyncio.new_event_loop()
        log("INFO", "SYS", "Program stopped.")
