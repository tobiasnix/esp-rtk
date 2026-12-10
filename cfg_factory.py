# SPDX-License-Identifier: AGPL-3.0-only
"""Factory reset and setup credential helpers."""
import os
from fsutil import random_token


def _remove_data(path):
    """Remove an owned runtime path, including nested archive/set folders."""
    try:
        mode = os.stat(path)[0]
    except OSError as error:
        if error.args and error.args[0] == 2:
            return
        raise
    if mode & 0x4000:
        for name in os.listdir(path):
            _remove_data(path + "/" + name)
        os.rmdir(path)
    else:
        os.remove(path)


def _copies(path, reset, suffixes=("", ".tmp", ".previous")):
    for suffix in suffixes:
        yield path + suffix, reset, True


def _tracker_paths(tracker, prefix=None, reset=True):
    """Describe a store and its staging stores without constructing a Tracker."""
    if prefix is None:
        paths = tracker
    else:
        # A new staging/benchmark Tracker uses constructor names, even if the
        # live owner moved one of its paths after construction. Allocate no
        # point store, caches or tracking state just to obtain those names.
        class Paths:
            pass
        paths = Paths()
        type(tracker)._init_storage_paths(paths, prefix)
    point_store = tracker.point_store
    manifest = paths.point_path + point_store.manifest_path[len(point_store.path):]
    for path in (paths.index_path, paths.checkpoint_path, paths.point_path, manifest):
        yield from _copies(path, reset)
    yield from _copies(paths.checkpoint_path + ".v4", reset, ("", ".tmp"))
    yield from _copies(paths.journal_history_path, reset, ("", ".tmp"))
    yield paths.point_path + ".g*-*.pjs", reset, True
    yield paths.point_path + point_store.quarantine_path[len(point_store.path):], reset, True
    for suffix in (".jsonl", ".jsonl.corrupt", ".jsonl.oversize", ".corrupt", ".oversize"):
        yield paths.segment_prefix + "*" + suffix, reset, True
    yield paths.archive_dir + "/", reset, True
    yield paths.path + ".upload.ndjson", reset, True
    # Retired monolithic journals are reset targets, never current writers.
    yield paths.path + ".jsonl", reset, False


def runtime_paths():
    """Yield (owned name/mask, remove on reset, currently written).

    A trailing slash owns a complete data directory. Other masks own files
    only; '*' is the sole wildcard. Retired upgrade remnants have written=False
    so they cannot justify stale entries in the current-runtime ignore block.
    Imports and allocations happen only when a reset or host check asks for it.
    """
    import cfg
    import ble
    import identity
    import parallel_benchmark
    from tracking import tracker
    from field_diagnostics import recorder
    from stakeout import store

    yield from _copies(cfg.CONFIG["config_file"], False)
    yield cfg.CONFIG["config_file"] + ".unreadable", True, True
    for path in (cfg.PENDING_CONFIG_FILE, cfg.LAST_GOOD_CONFIG_FILE, cfg.NTRIP_TRIAL_FILE):
        yield from _copies(path, True, ("", ".tmp", ".previous", ".unreadable"))
    yield from _copies(cfg.CONFIG_RESULT_FILE, False)
    yield cfg.CONFIG_RESULT_FILE + ".unreadable", True, True
    yield from _copies(identity.IDENTITY_FILE, False)
    yield from _copies(cfg.BOOTCOUNT_FILE, False)
    yield cfg.PLANNED_RESET_FILE, False, True
    yield cfg.ERRORLOG_FILE, False, True
    yield cfg.ERRORLOG_FILE + ".1", False, True
    for path in (ble._BOND_FILE, ble._BOND_TEMP_FILE, ble._BOND_PREVIOUS_FILE):
        yield path, True, True
    yield from _tracker_paths(tracker)
    for prefix in (tracker.path + ".restore", tracker.reactivate_path + ".stage"):
        yield from _tracker_paths(tracker, prefix)
    yield from _copies(tracker.restore_commit_path, True, ("", ".tmp"))
    yield from _copies(tracker.reactivate_path + ".commit.json", True, ("", ".tmp"))
    yield from _copies(tracker.reactivate_path + "-*.checkpoint.json", True, ("", ".tmp"))
    yield from _copies(recorder.prefix + ".state", True)
    yield recorder.prefix + "-*.jsonl", True, True
    yield store.root + "/", True, True
    # main._move_stakeout_root owns these historical names. Never infer a
    # legacy directory by trimming a configurable live root.
    legacy_root = "stakeout"
    yield legacy_root + "/", True, False
    for number in range(1, 10):
        yield legacy_root + ".conflict-%d/" % number, True, True
    yield "survey-export-*", True, False
    yield from _copies(parallel_benchmark.CONFIG_PATH, False)
    yield from _copies(parallel_benchmark.RESULT_PATH, False, ("", ".tmp"))
    yield from _tracker_paths(tracker, parallel_benchmark.PREFIX, False)


def runtime_path_matches(path, pattern):
    """Match the inventory's literal names and '*' masks without a boot import."""
    parts = pattern.rstrip("/").split("*")
    if len(parts) == 1:
        return path == parts[0]
    if not path.startswith(parts[0]):
        return False
    offset = len(parts[0])
    for part in parts[1:-1]:
        found = path.find(part, offset)
        if found < 0:
            return False
        offset = found + len(part)
    return path.endswith(parts[-1]) and len(path) - len(parts[-1]) >= offset


def _clear_runtime_data():
    from tracking import tracker
    from field_diagnostics import recorder
    recorder.stop()
    tracker._sync_journal(close=True)
    tracker.point_store.close()
    paths = tuple(runtime_paths())
    for name in os.listdir():
        for pattern, reset, _written in paths:
            if not reset or not runtime_path_matches(name, pattern):
                continue
            directory = bool(os.stat(name)[0] & 0x4000)
            if pattern.endswith("/"):
                if directory:
                    _remove_data(name)
            elif not directory:
                os.remove(name)
            break
    recorder.files = []
    recorder.session = None


def button_held(samples, required):
    consecutive = 0
    for value in samples:
        consecutive = consecutive + 1 if value == 0 else 0
        if consecutive >= required:
            return True
    return False


def factory_reset(config, defaults, clear_keys, save, log):
    previous = dict((key, config.get(key)) for key in clear_keys)
    for key in clear_keys:
        default = defaults.get(key, "")
        config[key] = [] if isinstance(default, list) else default
    if not save():
        config.update(previous)
        log("ERROR", "SYS", "Factory reset aborted: configuration could not be saved.")
        return False
    try:
        _clear_runtime_data()
    except Exception as exc:
        log("ERROR", "SYS", "Factory reset incomplete: operational data removal failed (%s)."
            % type(exc).__name__)
        return False
    try:
        from identity import rotate_stream_token
        rotate_stream_token()
    except Exception as exc:
        log("ERROR", "SYS", "Could not rotate stream token: %s" % exc)
    log("WARN", "SYS", "Factory reset completed; device identity retained.")
    return True


def generate_ap_password():
    return "gnss-" + random_token(6)


def new_boot_id():
    """A random identity for this boot (8 hex characters); kept in RAM only."""
    return random_token(4)
