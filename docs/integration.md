# Interface contract

This document defines the stable device contracts for integrations:
discovery, NMEA over TCP and Bluetooth LE, and the proprietary `$PESPS`
telemetry sentence. Machine-readable states and error codes stay English and
are never localised. JSON errors always use one envelope:

```json
{"error": "<code>", "message": "<English fallback>"}
```

Not every interface described here has to be enabled in every installation.
The complete endpoint list, including the survey API, is in
[technical.md](technical.md).

## Discovery

`GET /api/access` needs no session and is the entry point for a client. It
returns `schema_version` 2 and:

| Field | Content |
|---|---|
| `device_id` | Twelve uppercase hex characters derived from the factory MAC |
| `display_name` | For example `RTK-A1B2C3` |
| `access_state` | `CONNECTING`, `ONLINE`, `SETUP`, `RECOVERY`, `APPLYING`, or `ERROR` |
| `hostname` | For example `rtk-a1b2c3.local`, or `null` |
| `http_port` | Portal port, 80 by default |
| `nmea_tcp.canonical_port` | 10110 by default |
| `nmea_tcp.legacy_ports` | The compatibility ports, 2947 by default |
| `nmea_tcp.authentication_required` | Whether the `AUTH` handshake is in force |
| `nmea_tcp.authentication` | `AUTH <stream_token>\r\n`, or `null` when it is off |
| `ble_nus` | Advertising name, service, TX and RX UUIDs, and the pairing properties |

The device also answers mDNS on `224.0.0.251:5353` for the interface currently
in use. Besides the `A` record for `<hostname>.local` it serves `PTR`, `SRV`,
and `TXT` records for `_http._tcp.local` and for `_nmea-0183._tcp.local`,
including the `_services._dns-sd._udp.local` enumeration. The instance name is
the display name, the `SRV` target is `<hostname>.local` with the configured
port, and the `TXT` record carries `id=<device_id>`. Details and the captive
portal are in [technical.md](technical.md), *Discovery*.

Routers and phone hotspots do not always forward mDNS. When `.local` does not
resolve, use the current IP address; it is not stable without a DHCP
reservation.

## NMEA

Port 10110 is the canonical raw NMEA port; port 2947 is a compatibility
listener that can be switched off with `nmea_tcp_legacy_enabled`. Both TCP
ports and BLE receive the same checksum-validated NMEA stream with CRLF line
endings, including the `$PESPS` sentence below. At most
`nmea_tcp_max_clients` (4) TCP clients are served at once; a further
connection is closed.

Clients should recognise the device by the NUS service UUID rather than by an
exact device name, because the BLE advertising name can change (see below).

### TCP authentication

While `nmea_tcp_auth_required` is active - the factory setting - the server
sends, immediately after the connection is established:

```text
AUTH REQUIRED\r\n
```

The client must then send exactly:

```text
AUTH <stream_token>\r\n
```

Rules enforced by the server:

- each byte of the line must arrive within five seconds of the previous one,
  the whole handshake (including the server's own writes) must finish within
  ten seconds of the connection being accepted, and the line must not exceed
  96 bytes,
- connections that are still authenticating and connected clients share
  `nmea_tcp_max_clients`; a connection beyond it is closed at once without a
  greeting,
- the token is compared without early termination on a wrong character,
- success is confirmed with `OK AUTH\r\n`, and only then does NMEA begin,
- on failure the server sends `ERR AUTH\r\n` where it still can and closes the
  connection.

The device-specific `stream_token` is neither the device code nor the BLE
passkey. It is a separate 128-bit secret and is served only to an
authenticated session, through `GET /api/label`.

Administrators change the mode with `GET`/`PUT /api/tcp-auth` or under
**Device -> Connections** (device access). With authentication switched off, a
new connection receives **no greeting and no protocol bytes at all**: the first byte belongs
to the raw NMEA stream. Existing connections are not renegotiated. Clients
must read `authentication_required` from `/api/access` instead of inferring
the mode from a timeout.

`POST /api/stream-token/rotate` issues a new token, closes the sockets of
the currently connected TCP clients and ends their connections; a handshake
that started before the rotation is not admitted. The response waits until all
clients are closed (at worst `nmea_tcp_max_clients` x 5 s with hanging clients;
on MicroPython the close is practically instant). BLE bonds are unchanged.

### Bluetooth LE

BLE NUS uses LE Secure Connections with MITM-protected passkey pairing. Both
characteristics require an encrypted link, and the firmware notifies only
connections it has seen become encrypted *and* authenticated.

| Characteristic | UUID |
|---|---|
| Service | `6e400001-b5a3-f393-e0a9-e50e24dcca9e` |
| TX (notify, device to client) | `6e400003-b5a3-f393-e0a9-e50e24dcca9e` |
| RX (write, client to device) | `6e400002-b5a3-f393-e0a9-e50e24dcca9e` |

The advertising payload carries the service UUID; the local name is in the
scan response. When an IP address is available, the firmware appends it to the
advertising name for discoverability, as long as the whole name stays within
29 ASCII bytes. That name is not a stable identity - `device_id` is.

Bonds are stored on the device, so later connections normally need no passkey
again. A factory reset deletes all bonds. If a bond was removed on one side
only, delete it on the other side as well before pairing again.

BLE has no additional `AUTH` command. The ESP32-S3 supports neither Bluetooth
Classic nor SPP; integrations use BLE NUS, TCP, or USB.

## `$PESPS` version 1

Once per `telemetry_interval_sec` (1 s by default) the device emits one
proprietary sentence through the normal BLE and TCP fan-out:

```text
$PESPS,1,<device_id>,<uptime_s>,<ntrip_state>,<rtcm_stream_age_s>,<rtcm_bytes>,<msm>,<rssi>,<wifi_state>,<ble_drops>*HH\r\n
```

A synthetic example with a valid XOR checksum:

```text
$PESPS,1,A1B2C3D4E5F6,123,streaming,0.8,4711,4+7,-63,sta,0*4B\r\n
```

Rules:

- `device_id`: twelve uppercase hex characters, no separators;
- `ntrip_state`: `disabled`, `waiting_wifi`, `connecting`, `streaming`,
  `backoff`, `auth_error`, or `mount_error` - no other value is publishable.
  A stream whose corrections are stale stays `streaming` here; the stale
  substate is not part of the sentence;
  Internal values are mapped before publication. A client parked after
  `ntrip_max_retries` reports `backoff` here, or `auth_error`/`mount_error`
  when its last attempt ended with that permanent error; the reason,
  `retries_exhausted`, is only in `last_ntrip_error_code` (`/status`). The client
  stays parked until a restart, a caster change, or a Wi-Fi loss. `caster_error` and
  `protocol_error` are error codes, not states;
- `rtcm_stream_age_s`: the arrival age, the age of the last RTCM frame
  received by the device, rounded to 0.1 s. It is not GGA field 13 and not the
  MSM epoch age (both are defined in the *Correction ages* section of
  [technical.md](technical.md#correction-ages)), and it stays empty until the
  first frame of this boot has arrived;
- `rtcm_bytes`: monotonically increasing since start-up;
- `msm`: the received MSM families, sorted and joined with `+`, for
  example `4+7`;
- `rssi`: the station RSSI, or empty when no station link exists;
- `wifi_state`: `down`, `ap`, `sta`, or `sta_ap`;
- unknown values are empty fields, never localised placeholders;
- `HH`: two uppercase hex digits, the XOR over the bytes between `$` and `*`;
- the complete line stays at 120 bytes or shorter; the firmware refuses to emit
  a longer one;
- compatible fields may only be appended. Reordering or changing the meaning
  of a field requires a new integer sentence version;
- the producer enqueues with a non-blocking operation. When the queue is full,
  telemetry is dropped and counted; GNSS never waits for it.

`telemetry_interval_sec = 0` disables the sentence.

`$PESPS` version 1 is unchanged by the exact-position work: it carries the
arrival age and no position, no epoch age, and no fix freshness. A client that
needs those reads `GET /api/ui/live`, described in [technical.md](technical.md).

In GGA-derived data, the correction age and the station ID stay nullable, and
a station ID keeps its leading zeros because it is carried as a string.

## Survey coordinates and heights

Positions are exact integers. Read the integer fields; the float fields are
display values.

| Where | Fields |
|---|---|
| The live fix: `current_fix` in `GET /api/ui/live`, `fix` in `GET /status` | `lat_e8` and `lon_e8` in units of 1e-8 degree, `alt_mm` and `geoid_sep_mm` in millimetres. `lat_e8`, `lon_e8`, `lat`, and `lon` are `null` at fix quality 0 or when the receiver's text is not a valid NMEA coordinate (no hemisphere, minutes of 60 or more, a sign, a space, an exponent), and `alt_mm` and `geoid_sep_mm` (with `alt`, `altitude_msl_m`, and `geoid_sep_m`) are `null` when the field is empty or not a plain decimal number. Every float is derived from its integer and is `null` exactly when the integer is. Before the first GGA has been parsed the position and other GGA-derived keys are absent altogether (the object then holds `qual`, `fix_status_text`, `sats`, the freshness fields, and `pending_gst`, plus `held_receiver_accuracy` while that is pending), so check `qual` first and then read the keys. `lat`, `lon`, and `alt` are floats for display only; on the device they are 32-bit and resolve a latitude only to about 0.4 m |
| Stored points: the NDJSON backup, `GET /api/tracking/line`, `GET /api/tracking/map` | the triple `[lon_e8, lat_e8, alt_mm]`, longitude first, as JSON integers |
| GeoJSON and CSV exports | the same values as exact decimal text: eight fraction digits for longitude and latitude, three for the height |

A client that needs degrees divides by 100 000 000. The integers are the
receiver's NMEA text converted with integer arithmetic and rounded half up once
at 1e-8 degree (an averaged measurement stores the integer mean); the firmware
does not transform or re-project them.

Every measurement states its `precision`. `e8` marks a point measured by a
firmware that stores schema 5. `legacy_float32` marks a point converted from
schema 4 or older, whose integers are no better than the 32-bit floats they
came from (about 0.4 m in latitude). Treat a `legacy_float32` coordinate as
approximate. It also lacks the geoid separation, ellipsoid height, antenna
height, reference frame, epoch, and mountpoint that newer points carry. In the
stored data and in an NDJSON backup those keys are absent or `null`. The
exports normalise them: GeoJSON shows `null` for the missing height values and
for the epoch and `unknown` for the frame, and the CSV leaves the cells empty
and prints `unknown` for the frame. The MSL height (`altitude_msl_m`) of a
legacy point is kept, as approximate as its position.

In GeoJSON the third value of `[lon, lat, alt]` is the MSL height of the
antenna phase centre. That keeps existing consumers working, but RFC 7946
expects an ellipsoidal height there. Read the ellipsoidal height from
`altitude_ellipsoid_m`, the ground height from `ground_height_msl_m`, and the
reference of the height value from `height_reference`
(`antenna_phase_centre_msl`). The file-level `crs_note` says that no coordinate
is transformed.

The GeoJSON is nominally WGS84, as RFC 7946 prescribes, but each coordinate
carries the values of the frame named by its `reference_frame` (`tracking/frames.py`
`CRS_NOTE`).

`reference_frame` (and `reference_frame_epoch`) states the frame of the
horizontal position: for RTK solutions (fix quality 4 or 5) the label the
operator configured for the correction service, `WGS84/ITRF` for any other
fix, and `unknown` where no label was configured. It is a label, not a
verified fact. A line export reports `mixed` when its vertices differ.

`reference_frame_source` says how the label is known: `recorded` (stored with the
measurement), `assigned` (the user gave the project's RTK points without a frame
a frame afterwards; this is a statement by the user, not a recording, and
nothing was transformed) or `null` where the frame is `unknown`. Every exported
measurement carries it, the point CSV has it as a column after
`reference_frame_epoch`, and a GeoJSON export names the project's assignment in
`frame_assignment`.

The live fix also carries `fix_age_ms`, `fix_seq`, `fix_rev`, `stale`, and
`pending_gst`, which tell a client whether the position is current. They are
defined in [technical.md](technical.md#live-fix-and-freshness-fields); a client
must not treat a fix with `stale: true` as a current position.

`rtcm.arrival_age_sec`, `rtcm.epoch_age_sec`, and the GGA correction age
(`correction_age_sec`) are three different ages. They are defined once, in
[technical.md](technical.md#correction-ages).

## Timestamps

`recorded_at` is the number of seconds since 2000-01-01T00:00:00Z. The device
and every backup use this one base, regardless of the platform that wrote
the file. To get Unix time, add the offset:

    unix_seconds = recorded_at + 946684800

The device clock is set by NTP or the receiver's RMC time and is re-stepped
to RMC time when it deviates by more than 1 s (checked on every RMC sentence).
A difference of one whole second is sub-second phase, not drift, and is left
alone. An NTP sync of an already valid clock (each Wi-Fi reconnect) that moves it by more than 1 s also counts
as a step. A step moves later timestamps by the deviation, so
`recorded_at` of consecutive points can jump forwards or backwards by a few
seconds at a step; each step is logged and appears in the field diagnostics as
a `clock_resync` event (reason `drift` or `ntp`). Durations and intervals on the device use a monotonic
tick counter and are not affected.

Example: `recorded_at` `86400` is `2000-01-02T00:00:00Z`.

A valid timestamp is a non-negative integer below 2**40. A restore refuses a
backup whose `recorded_at` is anything else, including a float such as
`86400.0`.

Exports and detail views also carry two derived fields. They are computed on
output, never stored, and ignored on restore:

- `recorded_at_utc` is the ISO 8601 UTC text of `recorded_at`
  (`YYYY-MM-DDTHH:MM:SSZ`), or `null` when `recorded_at` is not a valid
  timestamp. Consumers should prefer it: spreadsheets and GIS tools read the
  text without conversion.
- `clock_unsynced` is `true` when the point was recorded before the clock was
  set by NTP or RMC time (its timestamp then lies in the year 2000) or when
  the timestamp is invalid. It is also `true` for any date outside 2024-2099.
  Such timestamps must not be treated as real dates.

They appear in the GeoJSON `properties.measurement` of points and in the
`measurements[]` entries of lines, in the NDJSON backup, and in the map and
line detail data. In the CSV export they are the columns `recorded_at`,
`recorded_at_utc` and `clock_unsynced`, placed before `note`; there
`clock_unsynced` is written as `true` or `false`.

## Using the export in QGIS

Open a project's export actions and download **GeoJSON** for survey lines and
object points. The point CSV contains object points only; the NDJSON backup
is for device recovery rather than for GIS import. Check names, notes and
coordinates for confidential content before sharing either export.

1. Add the GeoJSON as a vector layer. QGIS may expose its point and line
   geometries as separate layers; inspect both geometry types.
2. Check the attribute tables, including `name`, `object_type`, `line_id`
   and the measurement-quality fields. Nested measurement objects may appear
   as JSON attributes depending on the QGIS/GDAL version.
3. Style lines by `name` and points by `object_type`. Filter related object
   points with `"line_id" IS NOT NULL`. If separate files are needed, split
   the line layer by a unique `name`.
4. Inspect gaps, height jumps and poor-quality points before accepting the
   survey. A displayed map alone does not validate its coordinate system.

The [QGIS data-loading guide](https://docs.qgis.org/3.44/en/docs/user_manual/managing_data_source/opening_data.html)
describes the geometry-selection dialog; the
[GDAL GeoJSON driver documentation](https://gdal.org/en/stable/drivers/vector/geojson.html)
explains mixed geometries and property handling.

Exports write longitude and latitude as exact decimal text with eight
fraction digits, longitude first. GeoJSON is nominally WGS84, but the values
remain in the frame named by `reference_frame`; no transformation takes place.
Check that label and its epoch before assigning a source CRS or transforming
into the coordinate system required for your work.

The third geometry ordinate remains the antenna's MSL height for compatibility,
although RFC 7946 expects ellipsoidal height. Use explicit attributes for
height work: `altitude_msl_m` is the antenna phase-centre height,
`geoid_separation_m` is the receiver's geoid separation, and
`altitude_ellipsoid_m` is their sum when both exist. `ground_height_msl_m`
subtracts the antenna height recorded at measurement time; without that height
it is `null`. Older points can lack those fields. A frame label and a derived
ground height do not perform an official horizontal or vertical transformation.
See [Survey coordinates and heights](#survey-coordinates-and-heights).

Keep a separate device backup for full restoration; GeoJSON is an exchange
format rather than a complete project archive.

## Related documents

- [technical.md](technical.md) - full HTTP API, NTRIP behaviour, data model
- [transport-security.md](transport-security.md) - what these transports protect
- [../README.md](../README.md) - hardware, install, field use
- [known-limitations.md](known-limitations.md) - known rough edges
