#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Offline 3500-vertex map read benchmark; only generated synthetic data.

Counts real file opens, seeks, reads and decodes before/after an implementation
change. Host elapsed/peak memory are diagnostic, never device acceptance.
"""
import argparse
import json
import tempfile
import time
import tracemalloc
from unittest import mock

import export_case


class ReadProbe:
    def __init__(self):
        self.counts = dict(opens=0, seeks=0, reads=0, read_bytes=0, decodes=0)
        self.handles = []

    def open(self, *args, **kwargs):
        handle = open(*args, **kwargs)
        self.counts['opens'] += 1
        self.handles.append(handle)
        probe = self

        class File:
            def seek(self, *args):
                probe.counts['seeks'] += 1
                return handle.seek(*args)
            def read(self, *args):
                probe.counts['reads'] += 1
                data = handle.read(*args)
                probe.counts['read_bytes'] += len(data)
                return data
            def close(self): return handle.close()
        return File()

    def run(self, tracker, missing_summary=False):
        if missing_summary:
            for line in tracker.projects[0]['lines']:
                line.pop('_summary', None)
        decode = tracker.point_store._decode
        def counted(value, include_measurement=True):
            self.counts['decodes'] += 1
            return decode(value, include_measurement)
        with mock.patch('pointstore.open', self.open, create=True), \
                mock.patch.object(tracker.point_store, '_decode', counted):
            started = time.perf_counter()
            chunks = tracker.iter_map_data(project_id=export_case.PROJECT_ID)
            try:
                # Consume without retaining an output cache or mock call history.
                size = sum(len(chunk.encode()) for chunk in chunks)
            finally:
                chunks.close()
            seconds = time.perf_counter() - started
        return dict(self.counts, seconds=round(seconds, 4), bytes=size,
                    closed=all(handle.closed for handle in self.handles))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--missing-summary', action='store_true')
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        tracker = export_case.build(tmp, export_case.large_export_payload(
            lines=2, vertices_per_line=1750, points=1))
        try:
            result = ReadProbe().run(tracker, args.missing_summary)
            tracemalloc.start()
            # Production iterator peak, without the probe retaining closed file
            # objects or mock wrappers. No output geometry cache is retained.
            sum(len(chunk) for chunk in tracker.iter_map_data(project_id=export_case.PROJECT_ID))
            result['host_stream_peak_bytes'] = tracemalloc.get_traced_memory()[1]
            tracemalloc.stop()
            print(json.dumps(result, sort_keys=True))
        finally:
            export_case.close(tracker)


if __name__ == '__main__': main()
