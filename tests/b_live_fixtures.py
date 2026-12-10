# SPDX-License-Identifier: AGPL-3.0-only
"""Shared M3 frame stress from integrated producers; separate encoding-only stress."""
import asyncio
import contextlib
from unittest import mock
from live_snapshot_fixtures import contract_env, WORST_ASCII_DEFAULTS
from rtcm_service_crs_fixtures import crs_1300, crs_1302
from fakes import sentence
from support import cfg, gnss, net, state, web
from measurement import MeasurementSession
from msm_proof_fixtures import observation
from measurement_fixtures import FakeReceiver, fake_clock


@contextlib.contextmanager
def common_live_worst_case(trial_state="reverted"):
    """Actual GNSS/CRS/tracker, trial and diagnostic producers on synthetic inputs."""
    with contract_env() as now, mock.patch.dict(web.CONFIG, WORST_ASCII_DEFAULTS):
        counter = web._instances["ntrip"].rtcm
        counter.feed(crs_1300('"' * 31, 20000) + crs_1302('"' * 31, 1, 31))
        fix = gnss.GNSSHandler.parse_gga(None, sentence(
            "GNGGA,120001.00,5000.00000000,N,00800.00000000,E,4,24,0.6,100.000,M,45.600,M,1.0,0054"))
        gst = gnss.GNSSHandler.parse_gst(sentence(
            "GNGST,120001.00,0.01,0.02,0.01,0.0,0.006,0.008,0.02"))
        with mock.patch("tracking.tracker"):
            state.app._last_update_ms = now - 1001
            state.app.update_fix(fix)
            state.app.attach_gst(gst)
        with network_diagnostics(trial_state):
            yield now


@contextlib.contextmanager
def network_diagnostics(phase="reverted"):
    """Drive #54/#57 owners; only persistence/task handover is replaced by host fakes."""
    with contextlib.ExitStack() as stack:
        names = [key for key in vars(cfg) if key.startswith("_NTRIP_TRIAL")]
        names += ["_RESTART_REQUIRED", "_CONFIG_FILE_PROTECTED", "_TASK_RELOADER"]
        for name in names:
            stack.enter_context(mock.patch.object(cfg, name, getattr(cfg, name)))
        stack.enter_context(mock.patch.dict(cfg.CONFIG, ntrip_enabled=True,
            ntrip_host="previous.invalid", ntrip_mount="M" * 8))
        stack.enter_context(mock.patch.dict(state.app.stats))
        stack.enter_context(mock.patch.object(cfg, "log"))
        stack.enter_context(mock.patch.object(net.field_recorder, "event"))
        stack.enter_context(mock.patch.object(cfg, "_trial_write", return_value=True))
        def save(changes):
            cfg.CONFIG.update(changes)
            return True
        stack.enter_context(mock.patch.object(cfg, "save_config", side_effect=save))
        cfg._NTRIP_TRIAL = None
        cfg._NTRIP_TRIAL_BLOCKED = cfg._CONFIG_FILE_PROTECTED = False
        cfg.set_task_reloader(lambda: True)
        # Prior working proof is supplied via the same owner callback as the client.
        cfg.set_ntrip_trial_source(lambda: True)
        if phase is not None:
            assert cfg.apply_live({"ntrip_host": "candidate.invalid"})
            cfg.ntrip_trial_tick(0, True, start=True)
            if phase == "confirmed":
                cfg.ntrip_trial_tick(1000, True, valid=True)
            elif phase in ("reverting", "reverted"):
                if phase == "reverting":
                    # Durable rejection, but restoration storage is temporarily unavailable.
                    with mock.patch.object(cfg, "save_config", return_value=False):
                        cfg.ntrip_trial_tick(60000, True, reason="unexpected_error")
                else:
                    cfg.ntrip_trial_tick(60000, True, reason="unexpected_error")
            assert cfg._NTRIP_TRIAL["state"] == phase
        machine = web._instances["ntrip"].machine
        state.app.stats["ntrip_config_loads"] = net.DIAGNOSTIC_MAX - 1
        machine.load()
        machine.retry_count = net.DIAGNOSTIC_MAX - 1
        # Avoid consuming the separate synthetic trial clock while measuring diagnostics.
        with mock.patch.object(net, "ntrip_trial_tick"):
            machine.begin_attempt()
        state.app.set_ntrip_state("backoff")
        uptime = stack.enter_context(mock.patch.object(state.app, "uptime_seconds", return_value=0))
        net.set_ntrip_error("unexpected_error")
        machine.rtcm.feed(observation())
        uptime.return_value = net.DIAGNOSTIC_MAX
        yield


def encoding_stress(snapshot):
    """Synthetic numeric encoding maxima; not a claim about one physical sample set."""
    snapshot["measurement_progress"].update(
        active=True, collected=29, total=30, phase="collecting", elapsed_sec=119.5,
        samples=[[536870, 8, 1, 0] for _ in range(10)], limit_sec=None,
        last_reject_reason=255)
    return snapshot


def running_live_snapshot(now, sse=True):
    """Capture the real source while collect(30) is still active at 29 accepted rows."""
    fix = dict(state.app.last_fix)
    receiver = FakeReceiver(fix)
    session = MeasurementSession(receiver)
    captured = []
    def step(clock):
        if session.progress["collected"] == 29:
            captured.append(web.ui_live_snapshot(now, sse=sse))
        receiver.last_fix = dict(fix, utc=str(clock["sleeps"]))
    with mock.patch.object(web, "measurement_session", session), fake_clock(now, step):
        asyncio.run(session.collect(30))
    return captured[0]


def live_wire_fixture():
    """Both protocols observe one tracker inventory and one device boot."""
    with common_live_worst_case() as now:
        http = running_live_snapshot(now, sse=False)
        wire = running_live_snapshot(now, sse=True)
    return {
        "source_base": "32e88207e2d971d1fa9149f2f6aec7b2d7cf43bc",
        "producer_fields": "Real #54 reverted trial, #55 collect(30) at29, #56 stored undo quality, "
                           "#57/#58 counters and #70 complete-CRC monotonic proof at maximum; "
                           "synthetic inputs only",
        "http": http,
        "wire": wire,
    }


if __name__ == "__main__":
    import json
    from pathlib import Path
    target = Path(__file__).parent / "fixtures/m3_live_wire_v2.json"
    target.write_text(json.dumps(live_wire_fixture(), indent=2) + "\n", encoding="utf-8")
