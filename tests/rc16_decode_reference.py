# SPDX-License-Identifier: AGPL-3.0-only
"""rc16's decode sites of #143, verbatim: the oracle for valid input.

#143 makes the decode() calls with an errors argument device-proof
(MicroPython 1.28 ignores the argument and raises UnicodeError). For every
input that worked on V17.0.0-rc16 (88355af) the answer, the exception type
and the order of flash effects must stay as they were. The texts below are
rc16's, compiled with the globals of their module (rc11_load_reference._compile),
so the patches of a test apply to them as to the live code; the native
equality test execs WEB, NET_FUNCTIONS and GNSS_CRC_RECORD in the device runtime. No test
discovery.
"""
import contextlib
from unittest import mock

import support  # noqa: F401 - initializes host paths and MicroPython fakes
import gnss
import net
import web
from rc11_load_reference import _compile

WEB = r'''
def url_decode(s):
    """Decode application/x-www-form-urlencoded data."""
    s = s.replace("+", " ")
    b = s.encode()
    res = bytearray()
    i = 0
    n = len(b)
    while i < n:
        c = b[i]
        if c == 0x25 and i + 2 < n:  # '%'
            try:
                res.append(int(b[i + 1:i + 3], 16))
                i += 3
                continue
            except ValueError:
                pass
        res.append(c)
        i += 1
    return res.decode("utf-8", "ignore")


def parse_post_data(data):
    """Parse URL-encoded form data, including incomplete fields."""
    params = {}
    if not data:
        return params
    try:
        text = data.decode("utf-8", "ignore")
    except Exception:
        return params
    for pair in text.split("&"):
        if "=" not in pair:
            continue
        key, value = pair.split("=", 1)
        params[url_decode(key)] = url_decode(value)
    return params


def parse_query(query):
    """Parse a query string with the same encoding rules as form data."""
    return parse_post_data(query.encode()) if query else {}


def _headers(header_lines):
    result = {}
    for line in header_lines[1:]:
        if b":" not in line:
            continue
        key, value = line.split(b":", 1)
        result[key.decode("ascii", "ignore").lower()] = value.strip().decode(
            "utf-8", "ignore")
    return result


def _send_failure(writer, error):
    """Step 1 of _answer_failure: the answer that names the failure (#19a E5, E6)."""
    if isinstance(error, MemoryError):
        gc.collect()
        writer.write(_DEVICE_BUSY_ANSWER)
    elif isinstance(error, StakeoutError):
        _send_stakeout_error(writer, error)
    elif isinstance(error, StorageReserveError):
        _send_api_error(writer, "507 Insufficient Storage", "storage_reserve", str(error))
    elif isinstance(error, StorageBusy):
        _send_api_error(writer, "503 Service Unavailable" if error.code == "survey_loading"
                        else "409 Conflict", error.code, str(error))
    else:
        _send_api_error(writer, "500 Internal Server Error", "internal_error",
                        "The device encountered an internal error.")


def _diagnose_failure(error):
    """Step 3 of _answer_failure: count and log what the failure says about the server."""
    if isinstance(error, asyncio.TimeoutError):
        # Browsers may open speculative connections without sending requests;
        # a timeout is therefore not an application error.
        log("DEBUG", "HTTP", "Connection closed without a request (timeout).")
    elif _connection_ended(error):
        log("DEBUG", "HTTP", "Client closed connection: %s" % error)
    elif isinstance(error, (StakeoutError, StorageBusy, StorageReserveError)):
        log("DEBUG", "HTTP", "Request refused: %s" % getattr(error, "code", "storage_reserve"))
    elif isinstance(error, MemoryError):
        app.stats["http_errors"] += 1
        log("ERROR", "HTTP", "HTTP handler out of memory.")   # a traceback allocates
        app.log_error("HTTP_Handler", "MemoryError")
    else:
        app.stats["http_errors"] += 1
        log("ERROR", "HTTP", "HTTP handler error.", print_traceback=True, exception=error)
        app.log_error("HTTP_Handler", str(error))


async def _handle_gnss_request(writer, path, method, query, body,
                               is_ap_request, headers):
    """Handle validated GNSS commands and the command-reply buffer."""
    if not _admin_allowed(is_ap_request, headers, method, query, body):
        _send_auth_refusal(writer, is_ap_request, headers, method)
        return
    if method == "GET":
        _http_send(writer, "200 OK", "text/plain; charset=utf-8",
                   "\n".join(gnss_replies) or "(no responses yet)",
                   {"Cache-Control": "no-store"})
        return
    gnss_obj = _instances.get("gnss")
    if gnss_obj is None:
        _http_send(writer, "503 Service Unavailable", "text/plain",
                   "GNSS handler is not running (safe mode?).")
        return
    if path == "/api/gnss-command" and "application/json" in headers.get("content-type", ""):
        try:
            sentence = ujson.loads(body.decode("utf-8")).get("sentence", "")
        except (ValueError, TypeError, AttributeError):
            sentence = ""
    else:
        sentence = body.decode("ascii", "ignore")
    # Waits for an RTCM frame boundary; a busy receiver input answers 503.
    ok, error = await gnss_obj.tx.command(sentence)
    if ok:
        _http_send(writer, "200 OK", "text/plain",
                   "sent - retrieve the response with GET /gnss")
    elif error in (COMMAND_BUSY, COMMAND_QUEUE_FULL):
        _http_send(writer, "503 Service Unavailable", "text/plain", error)
    else:
        _http_send(writer, "400 Bad Request", "text/plain", error)


def _log_request_rejected(reason):
    # Throttled per reason: a scan can reject many requests; the total is /status stats.http_rejected_requests.
    app.stats["http_rejected_requests"] = app.stats.get("http_rejected_requests", 0) + 1
    n = _REQUEST_REJECT_LOG.hit(reason)
    if n:
        log("WARN", "HTTP", "Request rejected: %s.%s" % (reason, throttle_note(n)))


async def _raw_export_answer(writer, method, query, is_ap_request, headers):
    """Write the raw route's answer (see _handle_tracking_raw); drains only while streaming.

    Admitted only while tracker.raw_export_refusal() is None (a final failed
    start-up without a writer); asked before the listing and before every
    chunk, so a start-up retry ends the download before its next read. A
    second export is 409 export_busy; a listing failure 500 raw_export_failed.
    Any failure after the header raises: the connection then ends without
    the END member. The one log line is INFO (console and RTC memory only)."""
    global _raw_export_active
    if not _admin_allowed(is_ap_request, headers, method, query):
        _send_auth_refusal(writer, is_ap_request, headers, method)
        return
    safe = bool(app.stats.get("safe_mode"))
    refusal = tracker.raw_export_refusal(safe)
    if refusal is not None:
        status, message = _RAW_REFUSALS[refusal]
        _send_api_error(writer, status, refusal, message)
        return
    if _raw_export_active:
        _send_api_error(writer, "409 Conflict", "export_busy",
                        "A raw survey export is already running.")
        return
    _raw_export_active = True
    attempt, started, sent, outcome = tracker.final_load_failure, time.ticks_ms(), 0, "complete"
    chunks = None
    try:
        startup = app.stats.get("tracking_startup") or {}
        try:
            chunks = tracker.iter_raw_store_tar(parse_query(query).get("archives") == "1", {
                "boot_id": BOOT_ID,
                "tracking_startup": {key: startup.get(key)
                                     for key in ("state", "code", "cause", "message")}})
        except Exception as error:     # the listing: answered, never logged to flash
            outcome = "failed " + type(error).__name__
            _send_api_error(writer, "500 Internal Server Error", "raw_export_failed",
                            "The survey files could not be listed.")
            return
        writer.write(("HTTP/1.0 200 OK\r\nContent-Type: application/x-tar\r\n"
                      "Connection: close\r\nCache-Control: no-store\r\n"
                      "X-Content-Type-Options: nosniff\r\n"
                      "X-Content-Notice: %s\r\nContent-Disposition: attachment; "
                      "filename=survey-raw-export.tar\r\n\r\n" % RAW_NOTICE).encode())
        while True:
            refusal = tracker.raw_export_refusal(safe, attempt)
            if refusal is not None:
                outcome = "stopped " + refusal
                raise asyncio.TimeoutError()
            try:
                chunk = next(chunks)
            except StopIteration:
                break
            writer.write(chunk)
            sent += len(chunk)
            await asyncio.wait_for(writer.drain(), RAW_EXPORT_DRAIN_SEC)
            await asyncio.sleep_ms(1)
    except Exception as error:
        if outcome == "complete":
            outcome = "interrupted " + type(error).__name__
        raise
    except BaseException:                 # cancellation
        outcome = "cancelled"
        raise
    finally:
        if chunks is not None:
            chunks.close()                 # closes the file it was reading
        _raw_export_active = False
        try:
            log("INFO", "EXPORT", "raw store %s bytes=%d ms=%d" % (
                outcome, sent, time.ticks_diff(time.ticks_ms(), started)))
        except Exception:
            pass


async def _handle_session_request(writer, method, headers, body, peer_ip,
                                  is_ap_request=False):
    """Handle administrator session inspection, login, and logout."""
    if method == "GET":
        session = _admin_session(headers)
        if session is None:
            _send_json(writer, {"authenticated": False}, "401 Unauthorized")
        else:
            _send_json(writer, {"authenticated": True,
                                "csrf_token": session["csrf"]})
        return
    if method == "DELETE":
        if (not _origin_allowed(headers, is_ap_request) or
                _admin_session(headers, True, body) is None):
            _send_auth_refusal(writer, is_ap_request, headers, method)
            return
        logout(headers.get("cookie", ""))
        _http_send(writer, "204 No Content", "text/plain", "",
                   {"Set-Cookie": "rtk_session=; Max-Age=0; Path=/; "
                                  "HttpOnly; SameSite=Strict"})
        return
    if not _login_origin_allowed(headers, is_ap_request):
        _http_send(writer, "403 Forbidden", "text/plain", "Origin rejected")
        return
    content_type = headers.get("content-type", "")
    if "application/json" in content_type:
        try:
            values = ujson.loads(body.decode("utf-8"))
        except (ValueError, TypeError):
            values = {}
    else:
        values = parse_post_data(body)
    expected = (app.identity or {}).get("device_code", "")
    session, error = login(values.get("device_code", ""), expected, peer_ip)
    if error:
        status = "429 Too Many Requests" if error == "blocked" else "401 Unauthorized"
        _http_send(writer, status, "text/plain", "Invalid device code.")
        return
    cookie = ("rtk_session=%s; Path=/; HttpOnly; SameSite=Strict; Max-Age=%d"
              % (session["token"], 8 * 60 * 60))
    next_path = _safe_return_path(values.get("next"))
    if "application/json" in content_type:
        _send_json(writer, {"csrf_token": session["csrf"], "redirect": next_path},
                   extra_headers={"Set-Cookie": cookie})
    else:
        _http_send(writer, "303 See Other", "text/plain", "Signed in",
                   {"Set-Cookie": cookie, "Location": next_path})

'''

NET_FUNCTIONS = r'''
def order_networks(configured, scan):
    """The order remains the one configured: the main network first, then the diversion networks. The scan is only used to jump over unreachable networks - every futile attempt takes seconds. Earlier, it was sorted by field strength. This sounded reasonable, but made the choice unpredictable: two reachable networks landed the device here, sometimes there - and thus under changing addresses that you had to search again. The form calls the "diversion networks" list; the word promises a ranking, and that's true now. Without scan (or if none of the configured networks appears) everyone is tried - the scan can be wrong, for example, a hidden network.
    """
    if not scan:
        return list(configured)

    visible_names = set()
    for entry in scan:
        try:
            visible_names.add(entry[0].decode("utf-8", "ignore"))
        except Exception:
            continue

    visible_networks = [(s, p) for s, p in configured if s in visible_names]
    return visible_networks or list(configured)

'''

NET_METHODS = r'''
class _Methods:
    async def _connect_sta_attempt(self):
        """Try visible networks in configured priority order, never by RSSI.

        A connected fallback stays connected until it is lost. For multiple
        candidates each attempt is bounded so a round takes at most one minute.
        """
        networks = configured_networks()
        if not networks:
            return False
        self._sta_attempts += 1

        try:
            if not self.wlan_sta.active():
                self._set_hostname()
                self.wlan_sta.active(True)
                await asyncio.sleep_ms(100)

            if self.wlan_sta.isconnected():
                app.stats["sta_ip"] = self.wlan_sta.ifconfig()[0]
                if not app.wifi_connected_event.is_set():
                    self._adopt_wifi_profile()
                app.wifi_connected_event.set()
                return True
        except OSError as e:
            log("ERROR", "WIFI", "Wi-Fi interface unavailable: %s" % e)
            app.log_error("WIFI", "active(): %s" % e)
            app.stats["sta_ip"] = "Failed"
            app.wifi_connected_event.clear()
            return False

        # A scan blocks the loop for about three seconds; while recording all
        # configured networks are tried in their configured order instead.
        self._connect_scan_missing = self._connect_scan_sec = None
        self._wifi_profile = None
        if len(networks) > 1 and not app.recording_active():
            scan = await self._scan()
            if scan is not None:
                # Bound new temporary state by configured profiles, not nearby APs.
                missing = set(item[0] for item in networks)
                for entry in scan:
                    try:
                        missing.discard(entry[0].decode("utf-8", "ignore"))
                    except (AttributeError, IndexError, TypeError):
                        pass
                self._connect_scan_missing = ["network-%d" % (index + 1)
                    for index, item in enumerate(networks) if item[0] in missing]
                self._connect_scan_sec = app.uptime_seconds()
            networks = order_networks(networks, scan)

        # At most four nets per round, otherwise it will take too long.
        networks = networks[:4]
        # Smartphone hotspots may be visible immediately but need several seconds
        # for WPA and DHCP after waking. Six seconds caused avoidable failovers.
        seconds = 15 if len(networks) == 1 else 12

        for ssid, password in networks:
            if shutdown_event.is_set():
                return False
            if await self._single_attempt(ssid, password, seconds):
                return True

        app.stats["sta_ip"] = "Failed"
        app.stats["wifi_ssid_active"] = ""
        app.wifi_connected_event.clear()

        # Putting the driver to rest. wlan.connect() switches on the ESP32 the automatic
        # reconnection: after a failed attempt, the driver in the background tries on
        # endlessly and jumps over the canals. STA, AP and BLE share a radio part - this
        # makes the configuration AP unusable and makes BLE starve to death.
        try:
            self.wlan_sta.disconnect()
        except OSError:
            pass
        return False

'''

GNSS_METHODS = r'''
class _Methods:
    async def run(self):
        log("INFO", "GNSS", "GNSS handler started.")
        buf = b""
        pos = 0   # start of the unscanned rest of buf
        # Arrival bounds (#100): buf[:seg] arrived after old_after, buf[seg:]
        # after new_after (ticks; None = unknown). Two segments suffice: a
        # rest that spans both keeps the older bound.
        seg = 0
        old_after = new_after = None
        last_read_time = time.ticks_ms()
        app.beat("gnss")
        app.start_receiver_watch(last_read_time)

        while not shutdown_event.is_set():
            current_time = time.ticks_ms()
            app.beat("gnss")
            chunk = None

            try:
                if self.tx.busy:
                    self.tx.pump(current_time)   # deadlines and rests of the writer
                self._ensure_gst_output(current_time)
                chunk = self._read_uart()
                # Checked after the read with a fresh reading: bytes that waited in
                # the driver during a stalled turn renew the data stamp first.
                read_done = time.ticks_ms()
                app.check_receiver_link(read_done)
                if chunk:
                    last_read_time = read_done
                else:
                    self._close_rate_window(read_done)

                if chunk:
                    # Lines are sliced off at a read position. Splitting off the
                    # rest per line copied the whole backlog for every sentence.
                    rest = len(buf)   # pos is 0: the tail of the last scan
                    rest_after = old_after if seg else new_after
                    buf = self._append_uart_chunk(buf, chunk)
                    if len(buf) == rest + len(chunk):
                        seg, old_after, new_after = rest, rest_after, self._chunk_after_ms
                    else:   # overflow kept a suffix: the older bound for all of it
                        seg = len(buf)
                        old_after = (_older_ticks(rest_after, self._chunk_after_ms)
                                     if rest else self._chunk_after_ms)
                    pos = 0
                    processed = 0
                    while True:
                        nl = buf.find(b"\n", pos)
                        if nl < 0:
                            break
                        raw = buf[pos:nl + 1]   # one slice per line, "\n" included
                        # The line arrived with its last byte.
                        after = old_after if nl < seg else new_after
                        pos = nl + 1
                        processed += 1
                        # Yield even when this line is later filtered or invalid.
                        # Otherwise a dropped fourth line can skip every yield.
                        if processed % NMEA_YIELD_INTERVAL == 0:
                            await asyncio.sleep_ms(0)
                            # Flash work can occupy every scheduler turn. Drain
                            # RX after each turn, not only after the entire old
                            # chunk, or several individually safe pauses can
                            # exhaust the driver's finite receive buffer.
                            more = self._read_uart()
                            if more:
                                rest = len(buf) - pos
                                rest_after = old_after if pos < seg else new_after
                                # Same arguments as before: the unscanned rest
                                # and the new bytes, so the overflow and peak
                                # figures stay the same.
                                buf = self._append_uart_chunk(buf[pos:], more)
                                if len(buf) == rest + len(more):
                                    seg, old_after = rest, rest_after
                                    new_after = self._chunk_after_ms
                                else:
                                    seg = len(buf)
                                    old_after = (_older_ticks(rest_after, self._chunk_after_ms)
                                                 if rest else self._chunk_after_ms)
                                pos = 0
                                last_read_time = time.ticks_ms()
                            current_time = time.ticks_ms()
                            app.beat("gnss")

                        try:
                            # Keep legacy filtering for unknown/proprietary lines,
                            # but never accept a whitelisted sentence repaired by
                            # silently dropping a corrupted non-ASCII byte.
                            # "ignore" drops exactly the bytes above 127.
                            text = raw.decode("ascii", "ignore")
                            ascii_error = len(text) != len(raw)
                            line_str = text.strip()
                        except Exception:
                            continue

                        if not line_str or not line_str.startswith("$"):
                            continue

                        nmea_type = line_str[3:6]
                        if ascii_error and nmea_type not in NMEA_WHITELIST:
                            # Replacing a talker byte can shift the decoded type;
                            # retain a recognizable type in the original framing.
                            raw_type = raw.strip()[3:6].decode("ascii", "ignore")
                            if raw_type in NMEA_WHITELIST:
                                nmea_type = raw_type
                        if nmea_type not in NMEA_WHITELIST:
                            # Answers to $PQTM/$PAIR commands run through the same
                            # stream but are not on the whitelist.
                            if line_str.startswith(COMMAND_PREFIXES):
                                remember_reply(line_str)
                            continue

                        # Validate every sentence before forwarding it to BLE or TCP clients.
                        if ascii_error or not GNSSHandler.check_nmea_checksum(line_str):
                            self._record_crc_error(raw[:-1], nmea_type, ascii_error,
                                                   len(buf) - pos)
                            continue

                        if nmea_type in ("GSV", "GSA"):
                            field_recorder.observe_nmea(line_str)

                        if nmea_type == "GSV":
                            if time.ticks_diff(current_time, self.gsv_reset_time) >= 1000:
                                self.gsv_count = 0
                                self.gsv_reset_time = current_time

                            if self.gsv_count >= CONFIG["gsv_limit_per_sec"]:
                                continue

                            self.gsv_count += 1

                        # A line that strip() shortened by exactly its CRLF is the
                        # payload as received; anything else is rebuilt as before.
                        if len(line_str) + 2 == len(raw) and raw.endswith(b"\r\n"):
                            payload = raw
                        else:
                            payload = (line_str + "\r\n").encode()
                        if not self.queue.put_nowait(payload):
                            app.stats["queue_overflows"] += 1
                            _note_queue_overflow()

                        if nmea_type == "GGA":
                            fix = self.parse_gga(line_str)
                            if fix:
                                fix["route_ready"] = self.route_startup.check(
                                    fix, time.ticks_ms(), clock_is_valid(),
                                    app.receiver_silences)
                                app.stats["route_startup"] = self.route_startup.status()
                                lost = self.route_startup.take_reset()
                                if lost:
                                    # Diagnostics only: a failing recorder never holds back the fix.
                                    try:
                                        field_recorder.event("route_guard_reset", lost)
                                    except Exception:
                                        pass
                                if (self.last_gst and self.last_gst.get("utc") == fix.get("utc")
                                        and time.ticks_diff(current_time, self.last_gst_time) <= 2000):
                                    fix["receiver_accuracy"] = dict(self.last_gst)
                                app.update_fix(fix)
                                app.stats["gga_parsed"] += 1
                        elif nmea_type == "RMC":
                            # The age bound decides; the bytes behind the line
                            # in the parse buffer and the driver are diagnostic.
                            self._sync_rmc_clock(
                                line_str, len(buf) - pos + self.uart.any(),
                                -1 if after is None else time.ticks_diff(time.ticks_ms(), after))
                        elif nmea_type == "GST":
                            gst = self.parse_gst(line_str)
                            if gst:
                                self.last_gst = gst
                                self.last_gst_time = time.ticks_ms()
                                self._gst_attempts = 0
                                app.stats["gst_output_state"] = "receiving"
                                app.stats["gst_output_error"] = None
                                app.attach_gst(gst)

                    # One copy of the unterminated rest per scan, not per line.
                    if pos:
                        if pos >= seg:
                            old_after = new_after
                        buf, pos = buf[pos:], 0
                        seg = len(buf)

                if chunk:
                    await asyncio.sleep_ms(1)
                elif time.ticks_diff(current_time, last_read_time) > 1000:
                    await asyncio.sleep_ms(100)
                else:
                    await asyncio.sleep_ms(5)

            except Exception as e:
                # Lines before the failing one are done, as with the former
                # split; the rest waits for the next read.
                if pos:
                    if pos >= seg:
                        old_after = new_after
                    buf, pos = buf[pos:], 0
                    seg = len(buf)
                error_msg = str(e)
                log("ERROR", "GNSS", "GNSS handler error.", print_traceback=True, exception=e)
                app.log_error("GNSS", error_msg)
                try:
                    # A UART that raises on every access is silent as well; the
                    # rate must not freeze at the value of the last good window.
                    failed_at = time.ticks_ms()
                    app.check_receiver_link(failed_at)
                    self._close_rate_window(failed_at)
                except Exception:
                    pass
                await asyncio.sleep(1)
        log("INFO", "GNSS", "GNSS handler task stopped.")
'''

GNSS_CRC_RECORD = r'''
class _Methods:
    def _record_crc_error(self, raw_line, sentence_type, ascii_error, pending_bytes):
        """Retain one bounded RAM record; do not write flash from the RX path."""
        now = time.ticks_ms()
        stripped = raw_line.strip()
        star = stripped.find(b"*")
        provided, calculated = None, None
        if star >= 0:
            provided = stripped[star + 1:star + 9].decode("ascii", "ignore")
            if stripped.startswith(b"$"):
                calculated = xor_checksum(stripped[1:star])
        try: available = self.uart.any()
        except Exception: available = None
        try: queue_depth = self.queue.qsize()
        except (AttributeError, TypeError): queue_depth = None
        stats = app.stats
        stats["crc_errors"] = stats.get("crc_errors", 0) + 1
        stats["nmea_last_crc_error"] = {
            "ticks_ms": now, "device_time_sec": int(time.time()),
            "crc_error_count": stats["crc_errors"], "sentence_type": sentence_type,
            "raw_length": len(raw_line),
            "raw_hex": ubinascii.hexlify(raw_line[:CRC_RAW_CAPTURE_BYTES]).decode(),
            "raw_truncated": len(raw_line) > CRC_RAW_CAPTURE_BYTES,
            "ascii_error": ascii_error, "dollar_count": raw_line.count(b"$"),
            "star_count": raw_line.count(b"*"),
            "checksum_provided": provided, "checksum_calculated": calculated,
            "pending_python_bytes": pending_bytes, "uart_available_bytes": available,
            "uart_rxbuf_config_bytes": CONFIG.get("uart_rxbuf_bytes", 16384),
            "uart_rx_bytes": stats.get("uart_rx_bytes", 0),
            "uart_rx_available_max": stats.get("uart_rx_available_max", 0),
            "uart_last_read_bytes": stats.get("uart_last_read_bytes", 0),
            "uart_read_gap_ms": stats.get("uart_read_gap_ms", 0),
            "uart_read_gap_max_ms": stats.get("uart_read_gap_max_ms", 0),
            "uart_last_read_ticks_ms": stats.get("uart_last_read_ticks_ms"),
            "uart_rx_rate_bytes_sec": stats.get("uart_rx_rate_bytes_sec", 0),
            "uart_rx_rate_window_ms": stats.get("uart_rx_rate_window_ms", 0),
            "since_last_uart_read_ms": (max(0, time.ticks_diff(now, self._uart_read_at))
                                        if self._uart_read_at is not None else None),
            "tracking_max_append_ms": stats.get("tracking_max_append_ms", 0),
            "nmea_queue_depth": queue_depth,
            "nmea_queue_overflows": stats.get("queue_overflows", 0),
            "tracking_queue_depth": stats.get("tracking_queue_depth", 0),
            "tracking_queue_max": stats.get("parallel_benchmark_queue_max", 0),
            "ble_queue_max": stats.get("ble_queue_max", 0),
            "tcp_queue_max": stats.get("tcp_queue_max", 0),
        }
'''

WEB_NAMES = ("url_decode", "parse_post_data", "parse_query", "_headers", "_send_failure",
             "_diagnose_failure", "_handle_gnss_request", "_log_request_rejected",
             "_raw_export_answer", "_handle_session_request")
_RC16_WEB = _compile(WEB, web)
_RC16_NET = _compile(NET_FUNCTIONS, net)
_RC16_NET_METHODS = _compile(NET_METHODS, net)
_RC16_GNSS = _compile(GNSS_METHODS, gnss)
_RC16_CRC_RECORD = _compile(GNSS_CRC_RECORD, gnss)
assert sorted(_RC16_WEB) == sorted(WEB_NAMES)


def rc16_web(name):
    """One rc16 function of web.py, bound to web's globals."""
    return _RC16_WEB[name]


def rc16_order_networks(configured, scan):
    return _RC16_NET["order_networks"](configured, scan)


@contextlib.contextmanager
def rc16_http():
    """handle_http_client (unchanged by #143) calls rc16's parsing and failure answers."""
    with contextlib.ExitStack() as stack:
        for name in WEB_NAMES:
            stack.enter_context(mock.patch.object(web, name, _RC16_WEB[name]))
        yield


@contextlib.contextmanager
def rc16_network():
    """NetworkManager connects with rc16's attempt and order_networks."""
    with contextlib.ExitStack() as stack:
        stack.enter_context(mock.patch.object(net, "order_networks", _RC16_NET["order_networks"]))
        stack.enter_context(mock.patch.object(net.NetworkManager, "_connect_sta_attempt",
                                              _RC16_NET_METHODS["_connect_sta_attempt"]))
        yield


@contextlib.contextmanager
def rc16_gnss():
    """GNSSHandler scans the UART with rc16's run and records with rc16's _record_crc_error."""
    with mock.patch.object(gnss.GNSSHandler, "run", _RC16_GNSS["run"]), \
            mock.patch.object(gnss.GNSSHandler, "_record_crc_error",
                              _RC16_CRC_RECORD["_record_crc_error"]):
        yield


__all__ = ["GNSS_CRC_RECORD", "NET_FUNCTIONS", "WEB", "WEB_NAMES", "rc16_gnss", "rc16_http", "rc16_network",
           "rc16_order_networks", "rc16_web"]
