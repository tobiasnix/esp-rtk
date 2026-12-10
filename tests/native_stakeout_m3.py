# SPDX-License-Identifier: AGPL-3.0-only
"""Run with native MicroPython: <script> <repository> <empty temporary folder>.

Only synthetic data in the supplied /tmp directory; no hardware or networking.
The caller creates that directory and removes it after examining results.
Set MICROPYPATH to the local MicroPython extmod folder for its asyncio package.
"""
import sys
import os
import json
import asyncio

repo, root = sys.argv[1:]
assert root.startswith("/tmp/") and os.listdir(root) == []
sys.path.insert(0, repo)
class cfg:
    @staticmethod
    def log(*args):
        pass
sys.modules["cfg"] = cfg
sys.modules["uasyncio"] = asyncio
import stakeout
import stakeout_progress


async def main():
    with open(repo + "/tests/fixtures/stakeout_sample_package.json") as source:
        package = json.load(source)
    package["reference_frame"] = "Frame-\u00e4"
    package["reference_frame_epoch"] = "2020.0"
    store = stakeout.TargetStore(root)
    pid = package["project_id"]
    result = await store.import_package(json.dumps(package).encode(), lambda pid: 123,
                                        lambda size: True)
    sid = result["set_id"]
    path = store.set_path(pid, sid)
    summary = stakeout._read_trailer(path, pid, sid)
    assert summary["layout"] == 3 and summary["reference_frame"] == "Frame-\u00e4"
    assert summary["summary_sha256"] == stakeout._summary_digest(summary)
    with open(path) as source:
        doc = json.load(source)
    assert doc["reference_frame"] == summary["reference_frame"]
    target = await store.find_target(pid, 123, sid + "/1/1")
    assert type(target["lat_e8"]) is int and target["lat_e8"] > 2 ** 32
    async with store.mutation():
        progress = stakeout_progress.ProgressLog(store)
        fold = await progress.load(pid, 123, True)
        tid = sid + "/1/1"
        cmd = "0123456789abcdef"
        event = stakeout_progress.manual_event(tid, 0, cmd)
        progress.append(fold, event)
        for _ in range(4):
            progress.append(fold, event)
        stakeout_progress.COMPACT_BYTES = 1
        assert await progress._compact(fold, lambda size: True)
        restored = await stakeout_progress.ProgressLog(store).load(pid, 123, True)
        assert restored.state(tid, []) == ("confirmed", "manual", 0, None)
        assert list(restored.rows([sid], [])) == [(tid, "confirmed", 0, "manual", None, None, None, None)]
        assert stakeout_progress.decide(restored, "confirm", tid, 0, "manual", [], False, cmd)[4]
        answer = stakeout_progress.answer(tid, "confirmed", "manual", 0, None, True)
        assert answer["actual"] is None and answer["quality"] is None and answer["dist_m"] is None
        # Same-generation skip must not overwrite a persisted completion.
        restored.apply(stakeout_progress.skip_event(tid, 0, cmd))
        assert restored.state(tid, [])[0] == "confirmed"
        restored.apply(stakeout_progress.reopen_event(tid, 1))
        assert restored.state(tid, []) == ("open", None, 1, None)
        print("PASS native M3 frame store, exact e8, trailer checksum, manual log, compaction, retry")


asyncio.run(main())
