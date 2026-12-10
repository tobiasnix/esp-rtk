# SPDX-License-Identifier: AGPL-3.0-only
"""rc15's point-store scan and vertex undo, verbatim: the oracle of #141.

#141 replaces the two points.pop() calls (MicroPython 1.28's array has no
pop) and nothing else. On CPython, where array.pop exists, every input must
give what V17.0.0-rc15 (395d6ca) gave: the same bytes on flash in the same
order, the same RAM index, the same exceptions. rc15_pointstore() makes every
FlashPointStore run the rc15 text of _scan_file_steps and remove_last,
compiled with pointstore's globals, so the os/open/ujson patches of a test
apply to it as to the live code. No test discovery.
"""
import contextlib
from unittest import mock

import support  # noqa: F401 - initializes host paths and MicroPython fakes
import pointstore
from rc11_load_reference import _compile

_POINTSTORE = r"""
class _Methods:
    def _scan_file_steps(self, path, number, strict=False):
        offset = 0
        records = 0
        digest = hashlib.sha256()
        clean = True
        with open(path, "r") as source:
            while True:
                raw = source.readline()
                if not raw: break
                encoded = raw.encode("utf-8")
                following = offset + len(encoded)
                try:
                    try:
                        value = self._decode(ujson.loads(raw))
                    except LegacyConversionError as error:
                        # Only this vertex is unusable: keep its bytes, skip it
                        # from the index and go on. The same rule applies in a
                        # strict scan, because the store it verifies skipped it
                        # too. A later tombstone of the line pops the last kept
                        # vertex, which may not be the one the undo meant.
                        value = {"record": "skipped", "order": error.order,
                                 "line_id": error.line_id}
                    order = int(value["order"])
                    line_id = value["line_id"]
                    if order <= self.max_order or not line_id:
                        raise ValueError("Invalid point-store record order or line.")
                    # Tombstone-only segments still belong to their line. A
                    # later rewrite must not drop its removes and revive points.
                    lines = self.segment_lines.get(number)
                    if lines is None:
                        lines = set(); self.segment_lines[number] = lines
                    lines.add(line_id)
                    if value["record"] == "vertex":
                        points = self.offsets.get(line_id)
                        if points is None:
                            points = _offsets(); self.offsets[line_id] = points
                        locator = (number << _OFFSET_BITS) | offset
                        points.append(locator)
                        if not strict:
                            self._remember_geometry(line_id, locator, value["coordinate"])
                    elif value["record"] == "skipped":
                        self.legacy_skipped.setdefault(line_id, []).append(order)
                    else:
                        points = self.offsets.get(line_id)
                        if points: points.pop()
                    self.max_order, offset = order, following
                    records += 1
                    self.scan_profile["scan_decoded_records"] += 1
                    digest.update(encoded)
                except (ValueError, TypeError, KeyError, AttributeError, IndexError):
                    if strict:
                        raise ValueError("Point-store validation failed; data unchanged.")
                    clean = False
                    break
                if records % SCAN_BATCH_RECORDS == 0:
                    yield offset
        physical = offset
        try:
            physical = os.stat(path)[6]
            if physical != offset:
                if strict:
                    raise ValueError("Point-store length changed during verification.")
                clean = False
                with open(path, "r+b") as target: target.truncate(offset)
                physical = offset
        except AttributeError:
            # MicroPython files have no truncate(): the tail stays on flash and
            # in segment_bytes (#41 D27; its recovery is issue #132).
            pass
        except OSError:
            if strict:
                raise ValueError("Point-store file unavailable during verification.")
            self.bytes_uncertain = True
        self._last_scan_digest, self._last_scan_clean = digest.digest(), clean
        self._last_scan_physical = physical
        yield offset

    def remove_last(self,order,line_id):
        order=int(order)
        if order<=self.max_order:return False
        self._refuse_unknown_end()
        value={"record":"remove","order":order,"line_id":line_id}
        raw=ujson.dumps(self._encode(value))+"\n";size=len(raw.encode("utf-8"));self._ensure_writer(size,line_id)
        step=time.ticks_ms()
        try:self._writer.write(raw)
        finally:note_storage_step("point_write",step)
        self._writer_bytes+=size;self.valid_bytes+=size;self.segment_bytes+=size;self._pending_writes+=1
        self.segment_lines.setdefault(self._writer_segment,set()).add(line_id)
        points=self.offsets.get(line_id)
        if points:
            removed=points.pop();self._cache.pop(removed,None)
            try:self._cache_order.remove(removed)
            except ValueError:pass
        self.max_order=order;self.sync();return True
"""

_RC15_POINTSTORE = _compile(_POINTSTORE, pointstore)
METHODS = ("_scan_file_steps", "remove_last")


@contextlib.contextmanager
def rc15_pointstore():
    """Every FlashPointStore scans and undoes with the rc15 code."""
    with contextlib.ExitStack() as stack:
        for name in METHODS:
            stack.enter_context(mock.patch.object(pointstore.FlashPointStore, name,
                                                  _RC15_POINTSTORE[name]))
        yield


__all__ = ["METHODS", "rc15_pointstore"]
