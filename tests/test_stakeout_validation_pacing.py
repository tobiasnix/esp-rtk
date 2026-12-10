# SPDX-License-Identifier: AGPL-3.0-only
"""stakeout store contracts, grouped by the production responsibility."""
from stakeout_store_fixtures import (
    FakeClock,
    SAMPLE_SET_ID,
    canonical_set_id,
    make_package,
    run,
    sample_package
)
import asyncio
import copy
import unittest
from unittest import mock
import stakeout

class TestMeterAndPacer(unittest.TestCase):
    """The per-operation meter and the pacer, on a clock the tests move."""

    def test_longest_block_counts_contiguous_local_work_not_suspensions(self):
        clock = FakeClock(self, suspension=500)
        timing = {key: 0 for key in stakeout.TIMING_KEYS}

        async def scenario():
            meter = stakeout._BlockMeter()
            clock.advance(30)                       # prefix work
            await stakeout._pause(meter)            # 500 ms in other tasks
            clock.advance(20)
            with mock.patch.object(stakeout.gc, "collect",
                                   lambda: clock.advance(40)):
                stakeout._timed_collect(timing)     # the timed gc.collect
            started = clock.ticks_ms()
            clock.advance(25)                       # statvfs
            meter.note("capacity", started)
            clock.advance(15)                       # suffix work
            meter.publish(timing)
            return meter

        meter = run(scenario())
        self.assertEqual(timing["gc"], 40)
        # 20 + 40 + 25 + 15 in one stretch; the 500 ms and the 30 ms before
        # the pause are not part of it.
        self.assertEqual(timing["longest_block"], 100)
        self.assertEqual(timing["pauses"], 1)
        self.assertEqual(timing["max_pause"], 500)
        self.assertEqual(timing["max_capacity"], 25)
        self.assertEqual(meter.suspended, 500)

    def test_prefix_stretch_is_measured_too(self):
        clock = FakeClock(self, suspension=10)

        async def scenario():
            meter = stakeout._BlockMeter()
            clock.advance(400)
            await stakeout._pause(meter)
            clock.advance(5)
            return meter.lap()

        self.assertEqual(run(scenario()), 400)

    def test_meters_of_overlapping_operations_are_independent(self):
        # While the first operation is suspended, a second one (an overview
        # listing, say) works and pauses on its own meter.
        clock = FakeClock(self, suspension=0)
        meters = {}

        async def other():
            meters["other"] = stakeout._BlockMeter()
            for _ in range(4):
                clock.advance(900)
                await stakeout._pause(meters["other"])

        async def first_operation():
            meters["first"] = stakeout._BlockMeter()
            clock.advance(10)
            await stakeout._pause(meters["first"])
            clock.advance(20)
            await stakeout._pause(meters["first"])
            clock.advance(5)
            meters["first"].lap()

        async def scenario():
            await asyncio.gather(first_operation(), other())

        run(scenario())
        first, other_meter = meters["first"], meters["other"]
        self.assertEqual((first.longest, first.pauses), (20, 2))
        self.assertEqual(first.largest, {kind: 0 for kind in stakeout._LARGEST})
        self.assertEqual((other_meter.longest, other_meter.pauses), (900, 4))
        self.assertGreaterEqual(first.max_pause, 900)

    def test_meter_survives_the_tick_counter_wrapping(self):
        clock = FakeClock(self, start=FakeClock.PERIOD - 60, suspension=30)

        async def scenario():
            meter = stakeout._BlockMeter()
            clock.advance(50)
            await stakeout._pause(meter)     # now past the wrap
            clock.advance(45)
            started = clock.ticks_ms()
            clock.advance(10)
            meter.note("read", started)
            return meter

        meter = run(scenario())
        self.assertLess(clock.ticks_ms(), 1000)
        self.assertEqual(meter.lap(), 55)
        self.assertEqual((meter.max_pause, meter.suspended), (30, 30))
        self.assertEqual(meter.largest["read"], 10)

    def test_pacer_yields_after_the_slice_for_many_tiny_items(self):
        clock = FakeClock(self, suspension=500)
        yields = []

        async def scenario():
            pacer = stakeout._Pacer(stakeout._BlockMeter())
            for item in range(1, 301):
                clock.advance(1)     # each vertex is tiny
                if pacer.due("coords"):
                    yields.append(item)
                    await pacer.pause()

        run(scenario())
        # 50 ms of local work, not the 128-vertex count; the 500 ms spent
        # suspended never counts as work.
        self.assertEqual(stakeout.SLICE_MS, 50)
        self.assertEqual(yields, [50, 100, 150, 200, 250, 300])

    def test_pacer_falls_back_to_the_counts_when_the_clock_stands_still(self):
        FakeClock(self)
        yields = {"targets": [], "coords": []}

        async def scenario():
            pacer = stakeout._Pacer(stakeout._BlockMeter())
            for kind in ("targets", "coords"):
                for item in range(1, 1001):
                    if pacer.due(kind):
                        yields[kind].append(item)
                        await pacer.pause()

        run(scenario())
        self.assertEqual(yields["targets"], list(range(32, 1001, 32)))
        self.assertEqual(yields["coords"], list(range(128, 1001, 128)))

    def test_pacer_counts_units_and_resets_after_a_pause(self):
        FakeClock(self)

        async def scenario():
            pacer = stakeout._Pacer(stakeout._BlockMeter())
            seen = [pacer.due("coords", 16) for _ in range(8)]
            await pacer.pause()
            return seen, pacer.due("coords", 16)

        seen, again = run(scenario())
        self.assertEqual(seen, [False] * 7 + [True])
        self.assertFalse(again)

    def test_pacer_survives_the_tick_counter_wrapping(self):
        clock = FakeClock(self, start=FakeClock.PERIOD - 20)
        pacer = stakeout._Pacer(stakeout._BlockMeter())
        clock.advance(49)
        self.assertFalse(pacer.due("coords"))
        clock.advance(1)
        self.assertTrue(pacer.due("coords"))

    def test_validation_yields_after_the_slice_and_keeps_the_count_backstop(self):
        clock = FakeClock(self)
        real_coord = stakeout._coord

        def slow_coord(*args):
            clock.advance(1)
            return real_coord(*args)

        pauses = []
        real_pause = stakeout._pause

        async def pause(meter):
            pauses.append(clock.now)
            await real_pause(meter)

        package = make_package(targets=1, lines=1, coords_per_line=500)
        with mock.patch.object(stakeout, "_pause", pause), \
                mock.patch.object(stakeout, "_coord", slow_coord):
            run(stakeout.validate_import(package))
        # The clock is looked at every COORD_STEP vertices: 64 ms of work is
        # the first look past the 50 ms slice (the count alone gives 3). The
        # 53 ms left over at the end of the vertices make the first target
        # yield once more.
        self.assertEqual(len(pauses), 501 // 64 + 1)


class TestValidationPacing(unittest.TestCase):
    """validate_import looks at the clock at every kind of item (C3)."""

    SLICE_COST = 2 * stakeout.SLICE_MS      # one such item uses up the slice

    def trace(self, package, **costs):
        """The checked items and the pauses between them, in order.

        costs maps a checker name (_part_head, _skipped, _target, _coord) to
        the ms one call of it takes on the fake clock.
        """
        clock = FakeClock(self)
        log = []
        counts = {}
        real_pause = stakeout._pause

        async def pause(meter):
            log.append(("pause",))
            await real_pause(meter)

        def timed(name):
            real = getattr(stakeout, name)

            def checker(*args):
                counts[name] = counts.get(name, 0) + 1
                log.append((name, counts[name]))
                clock.advance(costs.get(name, 0))
                return real(*args)
            return checker

        patches = [mock.patch.object(stakeout, "_pause", pause)]
        patches += [mock.patch.object(stakeout, name, timed(name))
                    for name in ("_part_head", "_skipped", "_target", "_coord")]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        plan = run(stakeout.validate_import(package))
        return log, plan

    def assert_pause_after_each(self, log, name, expected, every=1):
        items = [index for index, entry in enumerate(log) if entry[0] == name]
        self.assertEqual(len(items), expected)
        for index in items[every - 1::every]:
            self.assertEqual(log[index + 1], ("pause",), (name, log[index]))

    def test_every_part_head_is_a_service_point(self):
        points = make_package(targets=1)
        for part_index in range(1, 500):
            points["parts"].append(dict(points["parts"][0], feature_index=part_index))
            points["targets"].append(dict(points["targets"][0], part_index=part_index,
                                          lat_e8=5100000000 + part_index))
        log, plan = self.trace(points, _part_head=self.SLICE_COST)
        self.assertEqual(len(plan["parts"]), 500)
        self.assert_pause_after_each(log, "_part_head", 500)

    def test_every_skip_entry_is_a_service_point(self):
        package = sample_package()
        entry = package["source"]["skipped"][0]
        package["source"]["skipped"] = [dict(entry, feature_index=i) for i in range(50)]
        package["source"]["skipped_total"] = 50
        package["source"]["features"] = max(package["source"]["features"], 60)
        log, plan = self.trace(package, _skipped=self.SLICE_COST)
        self.assertEqual(len(plan["source"]["skipped"]), 50)
        self.assert_pause_after_each(log, "_skipped", 50)

    def test_every_target_is_a_service_point(self):
        log, plan = self.trace(make_package(targets=500), _target=self.SLICE_COST)
        self.assertEqual(len(plan["targets"]), 500)
        self.assert_pause_after_each(log, "_target", 500)

    def test_vertices_are_looked_at_every_sixteen(self):
        package = make_package(targets=1, lines=1, coords_per_line=2000)
        log, plan = self.trace(package, _coord=stakeout.SLICE_MS // 8)
        coords = sum(len(part["coords_e8"]) for part in plan["parts"])
        self.assertEqual(coords, 2000)
        self.assert_pause_after_each(log, "_coord", 2000, every=stakeout.COORD_STEP)
        # Nothing else yields: 2000 / 16 pauses, none between two looks.
        self.assertEqual(sum(1 for entry in log if entry == ("pause",)), 2000 // 16)

    def test_plan_ids_and_values_do_not_depend_on_the_pacing(self):
        package = sample_package()
        calm = run(stakeout.validate_import(copy.deepcopy(package)))
        slow = self.trace(copy.deepcopy(package), _part_head=self.SLICE_COST,
                          _skipped=self.SLICE_COST, _target=self.SLICE_COST,
                          _coord=self.SLICE_COST)[1]
        self.assertEqual(slow, calm)
        self.assertEqual(slow["set_id"], SAMPLE_SET_ID)
        self.assertEqual(slow["set_id"], canonical_set_id(package))
        for part in slow["parts"]:
            self.assertTrue(part["part_id"].startswith(SAMPLE_SET_ID + "/"))
        for target in slow["targets"]:
            self.assertEqual(target["tid"], "%s/%d" % (target["part_id"], target["seq"]))

    def test_exact_e8_values_survive_the_pacing(self):
        package = make_package(targets=2, lines=1, coords_per_line=40)
        package["parts"][1]["coords_e8"][3] = [-17999999999, 8999999999, -1234]
        package["parts"][1]["coords_e8"][7] = [18000000000, -9000000000, None]
        log, plan = self.trace(package, _coord=stakeout.SLICE_MS)
        self.assertEqual(plan["parts"][1]["coords_e8"], package["parts"][1]["coords_e8"])
        self.assertGreater(sum(1 for entry in log if entry == ("pause",)), 2)
        for sent, kept in zip(package["targets"], plan["targets"]):
            self.assertEqual((sent["lat_e8"], sent["lon_e8"]),
                             (kept["lat_e8"], kept["lon_e8"]))

    def test_skip_entry_errors_keep_their_paths_and_order(self):
        package = sample_package()
        package["source"]["skipped"][0]["reason"] = "nonsense"
        package["source"]["skipped_total"] = 99999
        with self.assertRaises(stakeout.StakeoutError) as caught:
            run(stakeout.validate_import(package))
        self.assertEqual(caught.exception.path, "source.skipped[0].reason")
