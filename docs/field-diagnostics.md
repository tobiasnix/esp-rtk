# Field diagnostics

The optional recorder in `field_diagnostics.py` stores a nominal five-second
diagnostic sample on the device, independently of survey points, distance
filtering, and Wi-Fi availability. Enable it on **Device -> Diagnostics**
before a controlled test. The portal header then adds `DIAG on` next to the
current fix. Stop the recorder and download the log soon after the test.

The ordinary support package (`GET /api/diagnostics`, *Download support
package*) contains the recorder status; the separate **Download field log**
button streams the recorded NDJSON history.

> **Do not attach either download to a public issue.** The field log contains
> measured positions, and the support package additionally contains configured
> and visible network names, the flight recorder, and the persistent error log.
> Strip or summarise them before sharing, or send them privately as described
> in [../SECURITY.md](../SECURITY.md).

A recorder that was enabled before a power cycle resumes after the restart,
keeping its session ID and creating a new random boot ID. Stop clears that
resume marker. Starting an already enabled recorder is idempotent; starting
after a stop creates a new session without erasing the retained earlier
sessions. A new installation starts with the recorder off.

## Recorded evidence

Every record carries a UTC string or `null` with an explicit `clock_valid`
flag, a monotonic `up_ms`, the boot ID, the session ID, a `kind`, and a `data`
object. UTC is never invented for an invalid clock - the clock counts as valid
only from the year 2024 on. A `boot` record includes the reset cause; never
read a reset cause alone as proof of an electrical defect.

| `kind` | Content |
|---|---|
| `segment` | First line of every file: schema, firmware version, sequence number, sample and flush interval, format notes |
| `boot`, `start`, `stop` | Session lifecycle; `boot` also carries the reset cause |
| `sample` | The periodic snapshot described below |
| `marker` | One of `marker`, `stationary`, `walking`, `hotspot_off`, `hotspot_on`, `power_off` |
| `fix_change` | Previous and new GGA quality, plus the GGA UTC field |
| `access_state`, `ntrip_state` | Transitions of the two published state machines |
| `wifi_attempt`, `wifi_result`, `wifi_lost`, `wifi_restored`, `wifi_backoff` | Station attempts and their outcome |
| `ntp` | `synchronized`, `failed`, or `deferred` (a recording was running; the sync runs after it ends) |
| `clock_resync` | A valid RTC was stepped: `reason` is `drift` after three paced, advancing RMC seconds confirm a deviation over 1 s, or `ntp` after an NTP correction over 1 s; `delta_s` is new minus old. GNSS steps include `old` / `new` as UTC text. Initial clock bootstrap and unconfirmed RMC deviations do not emit this event |
| `ntrip_first_data`, `ntrip_end`, `ntrip_error`, `ntrip_backoff` | Correction stream boundaries; `ntrip_end` carries the reason `eof`, `idle_timeout`, `stale_backlog`, or `reload` (a change of the caster settings ended the attempt; it is not counted as a failure); `ntrip_first_data`, `ntrip_end` and `ntrip_error` also carry the connection attempt's number `attempt`, `dns_ms` (`null` when not reached or unseparated), `connect_ms`, and `attempt_age_ms` (time since the attempt started) |
| `ntrip_substate` | The stream went stale or recovered: `previous`, `state` (`stale` or `null`), and `epoch_age_sec` at that moment; see below |
| `receiver_link` | The receiver UART went silent or resumed: `previous`, `state` (`silent` or `ok`), `silence_ms` |
| `line_paused` | The active survey line was paused after the pause reached the survey journal: `reason` is `capacity_limit` (the active-object limit stopped an automatic point), `storage_reserve` (the 20 % flash reserve stopped an automatic point) or `manual`; plus `used` and `limit` (active objects on the device), `line_id`, `vertex_count`, and `length_m` of that line. A paused line accepts no further points, so later automatic fixes add no second event |
| `line_resumed` | The paused line records again: `line_id` |
| `capture_attempt` | One per point capture attempt (`add_asset`, `add_vertex`, survey `start_line`), refused taps included; see [Capture attempts](#capture-attempts) |
| `route_guard_reset` | The route startup guard was ready and fell back, so automatic route points wait for another settle window (10 s): `reason` is `gap` (no fix for longer than the 15 s stall tolerance), `receiver_silence` (the receiver link reported a silence), `implausible_jump` (the position after a stall moved faster than 60 m/s), `position_invalid` (quality 0 or an unusable coordinate) or `clock_invalid`; `gap_ms` is the time since the last accepted fix. The guard runs for every GGA, also without a route line, so the event marks every loss of readiness; resets while it is still settling are not reported |

A `sample` record holds:

- the current GGA fix: UTC, quality, satellites, HDOP, latitude, longitude,
  altitude, the exact integers `lat_e8` and `lon_e8` (1e-8 degrees) and
  `alt_mm` and `geoid_sep_mm` (millimetres), `alt_ellipsoid_mm` (their sum,
  `null` unless both exist), the receiver's correction age
  (`correction_age_sec`), station ID, and the same-epoch GST horizontal and
  altitude standard deviations. `lat_e8` and `lon_e8` are `null` at fix quality
  0 or when the receiver's text is not a valid coordinate, and every fix
  field is `null` before the first GGA of a boot,
- the latest independent GST with its own epoch and a monotonic `gst_age_ms`,
  even while the GGA/GST pairing is still pending, plus `fix_age_ms` (tick-based
  age of the last published GGA; `null` before the first fix) with `fix_stale`
  (true once that age reaches `fix_stale_after_ms`, 3 s by default, and until a
  new GGA is published) and the actual interval as `sample_gap_ms`, and
  `loop_lag_max_ms`: the largest delay of a 100 ms event-loop ticker beyond its
  tick since the previous sample or the start of the recording, `null` if the
  ticker did not run. A marker does not create a sample, so a delay just before
  a marker appears in the next sample. These are maxima of about five-second
  windows and are not comparable with percentiles over individual ticks.
  `lag_steps` lists the stalls over one second in that window, at most four
  (later ones count in `stats.loop_lag_steps_dropped`), each as `[name,
  max_ms, sum_ms, count, lag_ms]`: the storage leaf step that took longest
  (`journal_flush`, `point_write`, `statvfs`, `recorder_close`, …), its
  duration, the summed duration and number of all leaf steps since the
  previous tick, and the stall itself; `null` without such a stall. Leaves are
  single storage calls or tight groups of them and never nest, so `sum_ms`
  counts each call once. Read a stall as `storage` when `sum_ms` is at least
  0.8 × `lag_ms`, `partial` when it is smaller but not 0, and `unknown` when
  nothing was tagged (name `null`). `unknown` is not "not storage": stakeout
  writes, configuration saves, recorder state, archive streaming, export and
  backup reads and the scans during load and verification are not tagged,
- `signal_summary`: checksum-valid GSV and GSA sentences compacted in RAM
  outside the GNSS receive path. `observations` keeps the latest talker,
  signal ID, satellite ID, elevation, azimuth, and C/N0 per satellite within
  the interval; `used_satellites` keeps the latest GSA membership per system.
  An empty interval means nothing was captured; stale observations are not
  repeated,
- `rtcm`: frame counts by message type, validated with CRC24Q, plus CRC
  failures, truncated frames, and the age of the last valid frame
  (`valid_frame_age_ms`; like the arrival age it shows that bytes keep coming,
  not how old their content is). Connection
  boundaries discard and separately count a partial frame instead of joining
  two unrelated TCP streams into a false CRC error. MSM records carry station,
  satellite and signal masks, the raw constellation-specific epoch, the
  multiple-message flag, and the active-cell count; distinct masks of the same
  type within one interval are retained,
- `wifi` (access state, profile, link state, radio RSSI and channel) and
  `ntrip` (state, endpoint label, byte and GGA counters, receive age, read
  timeouts, connection and chunk counters, receive-gap and UART write maxima,
  GGA failure and gap counters, name-resolution and TCP-connect durations
  (last and maximum) and the count of unseparated measurements, plus `epoch_age_sec` and `substate`: the epoch
  age of the last decoded MSM message in seconds, rounded to 0.1 s, and `stale` or
  `null`; see *Correction ages in the log* below),
- `storage`: flush count and the last and maximum write duration, and
  `open_max_ms`, `write_max_ms`, `close_max_ms` and `statvfs_max_ms`: the
  longest single open, write, close and free-space check of the recorder
  since the previous sample, `null` without one,
- `drops`: dropped events, dropped NMEA lines, dropped RTCM bytes,
- `tracking`: the survey store, `null` while it is still loading or
  unavailable. `used` and `limit` (active objects), `line_state` (`recording`,
  `paused`, or `null` without an active line), `pause_reason` (`capacity_limit`,
  `storage_reserve`, or `null`) and `queue_depth` (automatic points waiting for
  the flash write) are the values when the sample is taken. `appends`,
  `max_append_ms` and `appends_over_1000ms` (automatic points written, the
  longest write, the writes over 1 s) and `background_checkpoint_ms` (the
  longest background checkpoint) cover the interval since the previous sample
  and restart with every sample; both maxima are `null` when nothing was
  written. They differ from the `tracking_max_append_ms` and
  `tracking_appends_over_1000ms` counters of `/status`, which run since boot.
  `hook_errors` counts, since boot, line reports lost inside the tracker's
  observer: an exception while building or delivering one, or a report
  dropped because the observer itself changed a line. A line event the
  recorder refuses because its queue is full is counted in `drops.events`
  instead. `io_max_ms` holds the longest journal flush (`journal_flush`),
  survey-index encoding (`index_build`, CPU only) and publication
  (`index_replace`), free-space check (`statvfs`) and point-store flush
  (`point_flush`) since the previous sample, each `null` without one, and
  `index_writes` the index publications in that window. Three gauges keep
  their value across samples: `index_lag_events` (events since the survey
  index was last written; the index is a hint and is refreshed only by a
  compaction, a start-up that finds it missing or stale, a restore and a
  reactivation), `storage_bytes_valid` (whether the survey's storage-size
  counter is known to match the files) and `rewrite_pending` (a point-store
  rewrite that a compaction deferred),
- `runtime`: CRC errors, GGA parse errors, queue overflows, task restarts,
  `nmea_backlog_bytes` (the NMEA receive backlog behind the latest RMC line),
  `nmea_backlog_max_bytes` (its peak over the current and the previous
  five-second window, so every sample sees each peak at least once), and
  `clock_backlog_skips` (RMC clock checks skipped because of a receive
  backlog). These three are diagnostics only, not inputs to any decision, and
  are `null` when the GNSS task does not report them. `capture_event_errors`
  (capture attempts whose record could not be built or queued) and
  `capture_drain_timeouts` (tracking answers closed after 10 s without the
  client taking them) are `null` until they first happen; `http_busy_503`
  counts connections answered `503` at the connection limit since boot;
  `dropped_capture_events` counts capture attempts dropped from the full
  reserved room (see below). The recorder status reports
  `dropped_capture_events` too, and its `pending_records` counts both queues.

`line_paused` and `line_resumed` are sent once their journal record is
flushed: a pause that reached flash is reported, and a pause that did not
reach flash is not. No survey-index write follows a line or project event. Starting a recording discards the tracker's append window, so
the first sample covers only writes made during the recording.

### Capture attempts

A `capture_attempt` record is produced for every authorised `POST
/api/tracking` with a JSON object body whose action is `add_asset`,
`add_vertex`, or `start_line` without `"recording_mode": "route"`: saved
points, refusals, duplicates and busy answers alike. Unauthorised requests,
unparseable bodies, other actions, route starts and stakeout confirmations
produce none, and nothing is built while the recorder is off.

These records have their own room of 8 records, so samples, fix changes and
other events cannot displace them. A ninth record queued while eight are still
unwritten drops the oldest and counts `dropped_capture_events`. Both queues are
written in the order they were queued, whatever their `up_ms`: a `line_paused`
queued before a capture outcome is written before it. A record is never forced
to flash; it is written with the normal flush cadence. **Guarantee:** a
produced record stays queued until a successful write, and a failed write
keeps it, unless the room overflows (as above), the device restarts, or the
recordings are deleted. Building or queuing a record never changes the answer
of the capture; a failure counts `capture_event_errors`.

| Field | Content |
|---|---|
| `action` | `add_asset`, `add_vertex` or `start_line` |
| `result` | One of the results below |
| `method`, `n` | `single` (n 1), `fixed` (n 2 to 30) or `quality` (n the quality window); `null` when `samples` cannot be read |
| `wait_sec` | 0 when absent; `null` when invalid |
| `request_id` | Only an id that passed the format check |
| `phase`, `limit_sec`, `collected`, `rejected` | The run's own progress when its measurement ended; `null` when it was not admitted or another run replaced its progress |
| `waited_ms` | Waiting captures: admission to the gate opening, or to the outcome when the gate never opened; `null` otherwise |
| `measure_ms`, `prepare_ms`, `storage_ms` | Admission to the end of the measurement; from there to the storage call; the storage call; each `null` when not reached |
| `run_ms` | From the opening of the attempt (after the request was read and parsed) to the record |
| `accept_wait_ms` | From `accept()` of the connection to the start of its request handler |
| `request_read_ms` | From the handler start to the tracking route: request line, headers and body read, generic routing |
| `dispatch_ms` | From the tracking route to the opening of the attempt: authorisation and JSON parsing |
| `admit_ms` | From the opening of the attempt to its admission; `null` when it was not admitted |
| `reasons` | `timeout`: the last rejected reasons (else the answer's reasons); `refused`: the answer's reasons; otherwise `[]`; at most 13, never `null` |
| `fix_quality`, `fix_age_ms`, `correction_age_sec`, `gst_h`, `gate_open`, `line` | The receiver and line state when the record was built; `null` when unknown |

| `result` | When |
|---|---|
| `saved` | The storage call returned |
| `uncertain` | The storage call of a point raised after it began an append: the point may be stored |
| `partial` | The same for a survey `start_line`: the line may exist without its first point |
| `duplicate` | The duplicate guard answered `already_saved` |
| `timeout` | The wait window or the method window ran out |
| `refused` | The gate or another quality check refused before storage |
| `cancelled` | `cancel_measurement` or a newer measurement ended the run |
| `stale` | The fix was stale (a plain capture, or a method window) |
| `busy` | Another measurement was running or in flight |
| `capacity` | The point or line limit, the flash reserve, or a capacity pause of the line |
| `target` | No project, no recording line, another active line, or a project or line change while waiting |
| `unavailable` | Storage maintenance, a running benchmark, a pending restore install, a loading survey |
| `invalid` | Any other refused value (`wait_sec`, request id, object type, …) |
| `error` | Any other failure before storage, or the request task was cancelled |

The encoded record is about 0.72 KB for a typical timeout and at most about
1.04 KB (13 reasons, a 32-character id); even one tap every 10 s adds under
7 % to the sample stream.

The four admission intervals are contiguous; each is `null` exactly when one
of its two time stamps is missing (a test client without an accept stamp, an
attempt that was never admitted). Delay before `accept()` itself (the TCP
backlog) is not measured.

The `tracking` block and the backlog fields add about 280 bytes to a sample
of about 5.2 KB (median of the field test of 2026-11-08), which shortens the
retention of the ring by about 5 %. The storage instrumentation of #41
(`io_max_ms`, the index and storage gauges, the recorder maxima,
`http_busy_503` and `lag_steps`) adds about 330 bytes more when it is `null`
or 0 and at most about 580 bytes, another 6 to 11 %.

Comparing the NTRIP and storage counters between samples distinguishes a
silent transport from a pause caused by a diagnostic write.

Signal IDs in the RTCM section are **RTCM MSM IDs**, not NMEA GSV IDs. They
describe the content of the correction stream, not proof that the rover used
every signal or resolved its ambiguities; the parser decodes no phase
observations and no cycle slips. MSM header offsets follow the primary
implementation in
[RTKLIB, decode_msm_head](https://github.com/tomojitakasu/RTKLIB/blob/master/src/rtcm3.c).
CRC validation proves frame integrity, not the correctness or completeness of
the correction service.

Network names, passwords, URLs, and raw exception messages do not enter the
event payloads. Wi-Fi events name the profile as `network-1`, `network-2`, and
so on - the effective configured order - or `unconfigured`; NTRIP events name
the endpoint as `primary` or `fallback`, and an `ntrip_error` carries the
exception class name and errno rather than its message. An `ntrip_end` with
reason `idle_timeout` includes the measured monotonic silence and the
configured threshold (`ntrip_idle_timeout_sec`, 15 s by default), and one with
reason `stale_backlog` includes the `epoch_age_sec` at that moment. The
attempt timing on `ntrip_first_data`, `ntrip_end` and `ntrip_error` places every
resolution in time without an extra event: it began `attempt_age_ms` before the
event's `up_ms` and ended `dns_ms` later. When the address format of the
resolver result is not recognized, resolution and connect cannot be separated:
`dns_ms` is `null` and `connect_ms` covers the whole attempt.

## Correction ages in the log

The three ages (arrival age, epoch age, and the receiver's correction age) are
defined once, in [technical.md](technical.md#correction-ages); this section
only says where each one appears in a recording.

| Age | Where in the log |
|---|---|
| Arrival age | `rtcm.valid_frame_age_ms` and `ntrip.flow.rx_age_ms` in each sample: bytes are or are not arriving (two different indicators, see below) |
| Epoch age | `ntrip.epoch_age_sec` in each sample, and `epoch_age_sec` in the `ntrip_substate` event and in an `ntrip_end` with reason `stale_backlog` |
| Receiver correction age | `fix.correction_age_sec` in each sample (GGA field 13) |

The two receive indicators measure different events and are not interchangeable.
`rtcm.valid_frame_age_ms` (the recorder's `CorrectionProbe`) is the time since
the last complete RTCM frame whose CRC was valid. `ntrip.flow.rx_age_ms` (the
`NtripClient`) is the time since the last chunk of bytes was received from the
caster, whatever it contained. Partial, malformed, or non-RTCM traffic can keep
`rx_age_ms` near zero while `valid_frame_age_ms` grows. The arrival age of
[technical.md](technical.md#correction-ages) (`RtcmCounter`) is a third stamp:
it is taken when the message number of a frame has been recognised, before the
frame is complete and without a CRC check, so it can be fresher than
`valid_frame_age_ms`.

`ntrip.epoch_age_sec` is `null` before the first plausible MSM epoch of a
connection, while the device clock is invalid, and after the epoch cache has
expired; `null` is not stale. Read the three together: an arrival age near zero
with a large epoch age is a caster that replays a backlog, which is what the
`stale_backlog` reconnect (`ntrip_reconnect_on_stale_sec`, off by default)
answers.

`ntrip.substate` is `stale` while the epoch age exceeds
`ntrip_max_epoch_age_sec` (15 s by default) and `null` otherwise. The
`ntrip_substate` event records each change while a stream is running. The
recorder does not write an event when the substate is cleared by the stream
itself, so the rule for a reader is: **a stream boundary or an `ntrip_end`
means substate `null`**. After an `ntrip_end` (any reason, `stale_backlog`
included), after a failed connection, and at the start of the next stream,
treat the substate as `null` until a new `ntrip_substate` event says `stale`,
even if the last such event before the boundary said `stale`; the samples
taken after the boundary show the true value. The
epoch age depends on the device clock; see
[known-limitations.md](known-limitations.md), *The epoch age drifts with the
device clock*.

Mark a fixed action just before performing it. A browser connected over Wi-Fi
cannot mark an action on the receiver while it is disconnected.

## Storage and timing limits

The recorder owns at most `MAX_SEGMENTS` (32) files of `SEGMENT_BYTES`
(128 KiB) each, named `field-diagnostics-<8 digits>.jsonl`, plus the resume
marker `field-diagnostics.state`. That is at most 4 MiB, outside the survey
storage. A new file is started when the next batch would exceed the segment
size; before it is created, files in excess of the limit are removed, oldest
owned file first. Every write additionally keeps a 20 % filesystem reserve
free, which can shorten retention further. No survey or configuration file is
ever removed to make room; if space cannot be reclaimed, the status reports
the error `storage_reserve` and the portal shows a storage error.

Recordings otherwise leave the device only through that rotation, through
*Delete recordings* (*Device -> Diagnostics*), or through the `delete` action
described below. A factory reset does not remove them. If a delete fails part
way, the status reports the error `delete_failed`.

Retention therefore depends on satellite and correction traffic. It is a
rolling window, not a guaranteed multi-hour archive.

Producers enqueue bounded data and never touch flash: at most 32 pending
records, 48 queued NMEA lines (lines longer than 160 bytes are dropped and
counted), and 16 KiB of queued RTCM (four full NTRIP reads). Corrections reach the GNSS UART before the
diagnostic capture. The worker turn handles one RTCM chunk and up to four
queued GSV/GSA sentences and then yields, storing compact observations instead
of raw sentences. Samples are buffered in RAM and flushed nominally every 30
seconds; `start`, `stop`, a resumed `boot`, and a marker are flushed
immediately. Flash operations and other tasks can delay the cadence;
`sample_gap_ms`, `loop_lag_max_ms`, the drop counters, and `max_write_ms`
expose those limits.

A power interruption can lose the pending interval and events and leave an
incomplete last line. Recovery starts a new segment and never appends to that
torn tail. Readers should ignore blank lines and report a malformed final line
instead of treating it as a complete record. Per-boot counters restart at
boot, so both UTC and uptime are needed around an RTC reset.

## Control and export

| Method | Path | Effect |
|---|---|---|
| GET | `/api/field-diagnostics` | Recorder status: enabled, session, boot, error, samples this boot, stored and limit bytes, segments, rotations, drop counters, `max_write_ms`, intervals, pending records |
| POST | `/api/field-diagnostics` | `{"action": "start"}`, `{"action": "stop"}`, `{"action": "mark", "label": "..."}`, or `{"action": "delete"}` |
| GET | `/api/field-diagnostics/export` | Streams the concatenated NDJSON as `field-diagnostics.ndjson` |

Every one of them requires a device-code session, and the `POST` additionally
requires the CSRF token and an acceptable `Origin`. The export refuses with
`409 diagnostics_busy` while the recorder runs or while another export is in
flight, and a start is refused with `409 diagnostics_refused` while an export
is running. The export preserves the raw bytes, separates two files with a
newline, and therefore isolates a torn tail from the next file.

`{"action": "delete"}` removes all recordings. It is accepted only while the
recorder is stopped and no export is running; otherwise it answers
`409 diagnostics_busy`. While a deletion runs, start, stop, mark, delete, and
export are refused with `409 diagnostics_busy` as well, and pending records
are discarded. The recorder removes one file per step with a short pause,
rewrites `field-diagnostics.state` as stopped without a session, and resets
the counters. The answer is the recorder status plus `freed_bytes` (the bytes
of the removed files; the flash actually freed is counted in whole blocks),
`delete_ms`, and `loop_lag_max_ms` (the largest event-loop delay the ticker
measured up to the answer; a stall right at the end may only show in the boot
maximum of `/status`). With nothing stored it answers `200` with
`freed_bytes` 0. If a file cannot be removed, the answer is
`503 diagnostics_storage_error` with the remaining segments in `status` and
`error` set to `delete_failed`. Download the field log first: a deletion
cannot be undone, and a factory reset does not remove the recordings.

## A controlled field test

1. Enable field diagnostics, obtain RTK FIXED, mark `stationary`, and wait
   five minutes.
2. Mark `walking`, walk 20-30 m, mark `stationary`, and wait two minutes.
3. Mark `hotspot_off`, switch the hotspot off, restore it, and mark
   `hotspot_on` once the browser has reconnected. Record the phone's own
   action times separately.
4. Mark `power_off`, briefly remove device power, and restore it. Confirm
   `DIAG on` after the restart, then wait for correction reception and a
   stable position.
5. Stop field diagnostics and download the field log and the support package;
   the export is refused with `409 diagnostics_busy` while the recorder is
   still running.
6. Delete the recordings once the log is downloaded.

Keep the acceptance gate unchanged during the test. Comparing FIXED to FLOAT
transitions with GSV C/N0, correction signal masks, CRC and drop counters, and
receive gaps separates a missing correction stream from a loss of satellite
tracking. It cannot by itself identify every antenna, multipath, or
carrier-ambiguity problem.

## Related documents

- [technical.md](technical.md) - HTTP API, NTRIP behaviour, storage layout
- [boot-sequence.md](boot-sequence.md) - where the recorder starts during boot
- [transport-security.md](transport-security.md) - who may read these endpoints
- [../SECURITY.md](../SECURITY.md) - how to report a finding privately

## Current device diagnostics (#57)

The authenticated support package and `/status` include `wifi`, `portal` and
`log_counts`. Wi-Fi evidence refers to the scan for the connection round, not a
fresh scan: `scan_age_sec` is monotonic, and `unseen:null` means unavailable or
skipped evidence. Only configured profile IDs appear in this new object. Driver
reconnection clears old missing-profile evidence.

`portal.auth_failures` counts checked invalid device codes since boot;
`portal.blocked` counts currently locked peers. Lockout refusals do not add
checked failures. These details also appear in `/api/access` only with a valid
administrator session. The counters disclose no peer addresses or codes.

`log_counts.error`, `.warn` and `.total` describe the retained persistent log,
including the rotated file; they are neither the short `app.errors` list nor the
RTC flight recorder. Rate-limit summaries have their parsed severity; restart,
history and repetition markers contribute only to total. Unwritten suppressed
messages are absent. `/status.log_entries` remains `.total`.

The package's `network` and the live snapshot's `network` expose
`ntrip_error_age_sec` and `ntrip_attempt`. Unknown ages are `null`; NTP clock
corrections never create or change an age. The attempt sequence follows the NTRIP
retry-success rule, with `null` while streaming. Ages, portal counts and published
attempts saturate at 536870911 (meaning at least that value). These fields are
current diagnostic views; the field recorder's event/sample format is unchanged.
