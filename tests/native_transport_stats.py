# SPDX-License-Identifier: AGPL-3.0-only
"""Native MP check: <script> <repository> [pre-change stats literal Python].

The cfg stub supplies constants/logging only. State, its four method parts,
typed views, dict/JSON, ticks, properties and asyncio are the actual firmware
or native MicroPython implementations. No hardware, network or filesystem writes.
Set MICROPYPATH to MicroPython's extmod folder for its asyncio package.
"""
import sys
import json
import asyncio

sys.path.insert(0, sys.argv[1])
class cfg:
    CONFIG = {'ap_ip': '192.168.4.1'}
    WATCHED_TASKS = ()

    @staticmethod
    def log(*args, **kwargs):
        pass

    @staticmethod
    def backoff_delay(attempt, base, cap):
        return min(base * 2 ** (attempt - 1), cap)

sys.modules['cfg'] = cfg
sys.modules['uasyncio'] = asyncio
import state
assert 'state.transport' not in sys.modules
owner = state.AppState()
assert type(owner.stats) is dict
assert not hasattr(owner, '_transport_stats')
assert 'gnss_msgs' not in owner.stats and 'wifi_ssid_aktiv' not in owner.stats
if len(sys.argv) > 2:
    namespace = {}
    with open(sys.argv[2]) as source:
        exec(source.read(), namespace)
    before = namespace['before']
    del before['gnss_msgs']
    del before['wifi_ssid_aktiv']
    # The separate alias-removal transition preserves values/schema. Native
    # hash order deliberately can differ; only a view-only transition is byte
    # identical to the old dictionary across dynamic insertions.
    assert owner.stats == before
    assert all(type(owner.stats[key]) is type(before[key]) for key in before)
    print('alias transition native initial byte order equal:',
          json.dumps(owner.stats) == json.dumps(before))

before_modules = sorted(sys.modules)
before_json = json.dumps(owner.stats)
view = owner.transport_stats
assert view is owner.transport_stats
assert sorted(key for key in sys.modules if key not in before_modules) == ['state.transport']
assert json.dumps(owner.stats) == before_json == json.dumps(view.to_dict())
assert view.to_dict() is not owner.stats
for target, name in ((view, 'gga_parsed'), (view.link, 'access_state'),
                     (view.system, 'task_restarts')):
    try:
        setattr(target, name, 99)
        raise AssertionError('property accepted a write')
    except AttributeError:
        pass

owner.stats = {'unknown': {'x': [1]}, 'task_restarts': 0, 'wifi_ssid_active': '',
               'gga_parsed': 0, 'ntrip_attempt': None}
assert list(view.link.to_dict()) == [key for key in owner.stats
                                     if key in ('wifi_ssid_active', 'ntrip_attempt')]
assert list(view.system.to_dict()) == ['task_restarts']
assert json.dumps(view.to_dict()) == json.dumps(owner.stats)
assert view.to_dict()['unknown'] is owner.stats['unknown']
assert view.ble_tx_bytes == 0 and view.link.access_state is None
owner.stats['gga_parsed'] = None
assert view.gga_parsed is None
owner.stats['gga_parsed'] = 0

async def main():
    changed = asyncio.Event()
    seen = asyncio.Event()

    async def writer():
        for count in range(1, 20):
            owner.stats['gga_parsed'] = count
            owner.stats['task_restarts'] = count
            changed.set()
            await seen.wait()
            seen.clear()

    async def reader():
        for count in range(1, 20):
            await changed.wait()
            changed.clear()
            assert view.gga_parsed == view.system.task_restarts == count
            assert view.to_dict()['gga_parsed'] == count
            seen.set()

    await asyncio.gather(writer(), reader())

asyncio.run(main())
print('PASS native lazy import, serialized dict, composition, read-only properties, owner replacement, async live reads')

if len(sys.argv) > 2:
    owner = state.AppState()
    view = owner.transport_stats
    for key, value in (('force_setup', False), ('tracking_startup', {'state': 'loading'}),
                       ('storage_recovery', {}), ('route_startup', {'state': 'ready'}),
                       ('wifi_profile', 'network-1'), ('last_ntrip_error_code', 'timeout'),
                       ('ble_tx_bytes', 9), ('ble_notify_retries', 2),
                       ('parallel_benchmark_state', 'running')):
        before[key] = value
        owner.stats[key] = value
        assert owner.stats == before
        assert all(type(owner.stats[key]) is type(before[key]) for key in before)
        assert json.dumps(owner.stats) == json.dumps(view.to_dict())
    print('PASS surviving values/schema and view/backing bytes through dynamic keys')
