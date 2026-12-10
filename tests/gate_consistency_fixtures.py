# SPDX-License-Identifier: AGPL-3.0-only
"""Shared fixtures for gate consistency; no test discovery or device access."""

import support  # noqa: F401 - initializes host paths and MicroPython fakes

GGA = {"lat": 50.0, "lon": 8.0, "alt": 123.4, "lat_e8": 5000000000, "lon_e8": 800000000,
       "alt_mm": 123400, "qual": 4, "fix_status_text": "RTK_FIXED", "sats": 24, "hdop": 0.6,
       "correction_age_sec": 0.5, "station_id": "0054"}


GST = {"source": "NMEA_GST", "horizontal_sigma_m": 0.01, "altitude_sigma_m": 0.02}


__all__ = [
    'GGA',
    'GST',
]
