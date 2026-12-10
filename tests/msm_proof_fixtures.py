# SPDX-License-Identifier: AGPL-3.0-only
"""Independent full RTCM MSM frames for proof and wire-contract tests."""
from fakes import payload_frame


def observation(number=1077, epoch=345000, station=54, more=False, cells=1):
    """Independent bit-string fixture: one satellite and signal, full MSM fields."""
    kind = number % 10
    bits = (format(number, '012b') + format(station, '012b') + format(epoch, '030b')
            + ('1' if more else '0') + '0' * 18
            + '1' + '0' * 63 + '1' + '0' * 31 + ('1' if cells else '0'))
    sat_bits = {1: 10, 2: 10, 3: 10, 4: 18, 5: 36, 6: 18, 7: 36}
    cell_bits = {1: 15, 2: 27, 3: 42, 4: 48, 5: 63, 6: 65, 7: 80}
    bits += '0' * (sat_bits[kind] + cell_bits[kind] * cells)
    bits += '0' * (-len(bits) % 8)
    return payload_frame(int(bits, 2).to_bytes(len(bits) // 8, 'big'))
