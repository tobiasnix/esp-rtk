# SPDX-License-Identifier: AGPL-3.0-only
"""Synthetic data and independent wire builders. No firmware imports or I/O."""

FIX = {"lat": 50.0, "lon": 8.0, "alt": 123.4, "qual": 4,
       "lat_e8": 5000000000, "lon_e8": 800000000, "alt_mm": 123400,
       "geoid_sep_mm": 45600,
       "fix_status_text": "RTK_FIXED", "sats": 24, "hdop": 0.6,
       "correction_age_sec": 0.5, "station_id": "0054",
       "receiver_accuracy": {"source": "NMEA_GST", "semi_major_sigma_m": 0.02,
                             "altitude_sigma_m": 0.04}}


FIX_E8 = dict(FIX)  # FIX carries the exact fields; the name keeps the average_fixes tests readable


FIX_FLOAT = {key: value for key, value in FIX.items()
             if key not in ("lat_e8", "lon_e8", "alt_mm", "geoid_sep_mm")}


GATE = {"required_fix": "RTK_FIXED", "min_satellites": 6, "max_hdop": 2.0,
        "max_correction_age_sec": 5.0, "max_horizontal_spread_m": 0.05,
        "max_gst_horizontal_sigma_m": 0.05, "max_gst_vertical_sigma_m": 0.1,
        "quality_window_samples": 5}


def nmea_checksum(body):
    """Independent reference implementation for test fixtures. Deliberately not imported from main.py - otherwise an error in the implementation would be mirrored by the fixtures and never fails.
    """
    value = 0
    for char in body:
        value ^= ord(char)
    return "%02X" % value


def sentence(body):
    return "$%s*%s" % (body, nmea_checksum(body))


def crc24(data):
    result = 0
    for byte in data:
        result ^= byte << 16
        for _ in range(8):
            result <<= 1
            if result & 0x1000000:
                result ^= 0x1864cfb
    return result


def payload_frame(payload):
    prefix = b'\xd3' + len(payload).to_bytes(2, 'big') + payload
    return prefix + crc24(prefix).to_bytes(3, 'big')


def msm(number=1077, station=54, satellites=(1, 12), signals=(2, 22)):
    values = format(number, '012b') + format(station, '012b') + format(345000, '030b')
    values += '0' * 19
    values += ''.join('1' if i in satellites else '0' for i in range(1, 65))
    values += ''.join('1' if i in signals else '0' for i in range(1, 33))
    values += '1' * (len(satellites) * len(signals))
    values += '0' * ((-len(values)) % 8)
    return payload_frame(int(values, 2).to_bytes(len(values) // 8, 'big'))


def rtcm_frame(number, payload_length=20):
    """Builds an RTCM3 frame with the specified message number."""
    payload = bytearray(payload_length)
    payload[0] = (number >> 4) & 0xFF
    payload[1] = (number & 0x0F) << 4
    header = bytes([0xD3, (payload_length >> 8) & 0x03, payload_length & 0xFF])
    return header + bytes(payload) + b"\xAA\xBB\xCC"      # CRC24Q (not checked)


def msm_epoch(number, epoch):
    """MSM frame whose 30-bit epoch field carries `epoch` (CRC is valid but unchecked)."""
    bits = format(number, '012b') + format(54, '012b') + format(epoch, '030b')
    bits += '0' * 19 + '0' * 64 + '0' * 32
    bits += '0' * ((-len(bits)) % 8)
    return payload_frame(int(bits, 2).to_bytes(len(bits) // 8, 'big'))


SUNDAY_0001 = (2026, 10, 18, 0, 1, 0, 6, 291)          # a Sunday, 00:01:00 UTC


SATURDAY_235959 = (2026, 10, 17, 23, 59, 59, 5, 290)


SATURDAY_210030 = (2026, 10, 17, 21, 0, 30, 5, 290)    # Moscow: Sunday 00:00:30


def position(second, **changes):
    fix = {"utc": "1200%02d.000" % second, "lat": 50.0, "lon": 8.0,
           "alt": 100.0, "lat_e8": 5000000000, "lon_e8": 800000000, "alt_mm": 100000,
           "qual": 1, "sats": 10, "hdop": 1.0}
    fix.update(changes)
    return fix
