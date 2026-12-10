# SPDX-License-Identifier: AGPL-3.0-only
"""Opt-in typed reads of the shared stats dictionary (#102).

Acquired through app.transport_stats, never imported by normal boot/status/SSE.
The owner remains the only data source, including after owner.stats replacement.
Properties describe existing values, without validating or coercing them. The
returned nested containers remain shared; to_dict() is a shallow snapshot only.
__slots__ describes the CPython layout, not a MicroPython memory saving or an
attribute-enforcement guarantee. Writers retain their existing module ownership.
"""


class _StatsView:
    __slots__ = ("_owner",)

    def __init__(self, owner):
        self._owner = owner

    def to_dict(self) -> dict:
        """Present scoped keys, in backing-dict order; never insert defaults."""
        # MicroPython dict iteration is hash-table order. Rebuilding a dict can
        # reorder it; copy() retains that layout, deletion retains survivors.
        result = self._owner.stats.copy()
        for key in self._owner.stats:
            if key not in self._fields:
                del result[key]
        return result


class LinkStats(_StatsView):
    __slots__ = ()
    _fields = (
        "wifi_reconnects",
        "ntrip_bytes",
        "ntrip_retries",
        "ntrip_backoff_sec",
        "ntrip_gga_sent",
        "ntrip_config_loads",
        "wifi_ssid_active",
        "ap_ip",
        "sta_ip",
        "net_mode",
        "access_state",
        "ntrip_state",
        "ntrip_substate",
        "ntrip_endpoint",
        "last_ntrip_error",
        "last_ntrip_error_code",
        "last_wifi_error",
        "wifi_profile",
        "ntrip_config",
        "ntrip_error_uptime_sec",
        "ntrip_attempt",
        "wifi_status_code",
    )

    @property
    def wifi_reconnects(self) -> int:
        return self._owner.stats.get("wifi_reconnects", 0)

    @property
    def ntrip_bytes(self) -> int:
        return self._owner.stats.get("ntrip_bytes", 0)

    @property
    def ntrip_retries(self) -> int:
        return self._owner.stats.get("ntrip_retries", 0)

    @property
    def ntrip_backoff_sec(self) -> int:
        return self._owner.stats.get("ntrip_backoff_sec", 0)

    @property
    def ntrip_gga_sent(self) -> int:
        return self._owner.stats.get("ntrip_gga_sent", 0)

    @property
    def ntrip_config_loads(self) -> int:
        return self._owner.stats.get("ntrip_config_loads", 0)

    @property
    def wifi_ssid_active(self) -> 'str | None':
        return self._owner.stats.get("wifi_ssid_active")

    @property
    def ap_ip(self) -> 'str | None':
        return self._owner.stats.get("ap_ip")

    @property
    def sta_ip(self) -> 'str | None':
        return self._owner.stats.get("sta_ip")

    @property
    def net_mode(self) -> 'str | None':
        return self._owner.stats.get("net_mode")

    @property
    def access_state(self) -> 'str | None':
        return self._owner.stats.get("access_state")

    @property
    def ntrip_state(self) -> 'str | None':
        return self._owner.stats.get("ntrip_state")

    @property
    def ntrip_substate(self) -> 'str | None':
        return self._owner.stats.get("ntrip_substate")

    @property
    def ntrip_endpoint(self) -> 'str | None':
        return self._owner.stats.get("ntrip_endpoint")

    @property
    def last_ntrip_error(self) -> 'str | None':
        return self._owner.stats.get("last_ntrip_error")

    @property
    def last_ntrip_error_code(self) -> 'str | None':
        return self._owner.stats.get("last_ntrip_error_code")

    @property
    def last_wifi_error(self) -> 'str | None':
        return self._owner.stats.get("last_wifi_error")

    @property
    def wifi_profile(self) -> 'str | None':
        return self._owner.stats.get("wifi_profile")

    @property
    def ntrip_config(self) -> 'str | None':
        return self._owner.stats.get("ntrip_config")

    @property
    def ntrip_error_uptime_sec(self) -> 'int | None':
        return self._owner.stats.get("ntrip_error_uptime_sec")

    @property
    def ntrip_attempt(self) -> 'int | None':
        return self._owner.stats.get("ntrip_attempt")

    @property
    def wifi_status_code(self) -> 'int | None':
        return self._owner.stats.get("wifi_status_code")


class SystemStats(_StatsView):
    __slots__ = ()
    _fields = (
        "uptime_sec",
        "task_restarts",
        "loop_lag_ms",
        "loop_lag_max_ms",
        "boot_count",
        "clock_resyncs",
        "reset_cause",
        "clock_source",
        "gnss_clock_error",
        "safe_mode",
        "force_setup",
        "clock_last_delta_s",
        "tracking_startup",
        "route_startup",
        "storage_recovery",
        "periodic_gc",
    )

    @property
    def uptime_sec(self) -> int:
        return self._owner.stats.get("uptime_sec", 0)

    @property
    def task_restarts(self) -> int:
        return self._owner.stats.get("task_restarts", 0)

    @property
    def loop_lag_ms(self) -> int:
        return self._owner.stats.get("loop_lag_ms", 0)

    @property
    def loop_lag_max_ms(self) -> int:
        return self._owner.stats.get("loop_lag_max_ms", 0)

    @property
    def boot_count(self) -> int:
        return self._owner.stats.get("boot_count", 0)

    @property
    def clock_resyncs(self) -> int:
        return self._owner.stats.get("clock_resyncs", 0)

    @property
    def reset_cause(self) -> 'str | None':
        return self._owner.stats.get("reset_cause")

    @property
    def clock_source(self) -> 'str | None':
        return self._owner.stats.get("clock_source")

    @property
    def gnss_clock_error(self) -> 'str | None':
        return self._owner.stats.get("gnss_clock_error")

    @property
    def safe_mode(self) -> 'bool | None':
        return self._owner.stats.get("safe_mode")

    @property
    def force_setup(self) -> 'bool | None':
        return self._owner.stats.get("force_setup")

    @property
    def clock_last_delta_s(self) -> 'int | None':
        return self._owner.stats.get("clock_last_delta_s")

    @property
    def tracking_startup(self) -> 'dict | None':
        return self._owner.stats.get("tracking_startup")

    @property
    def route_startup(self) -> 'dict | None':
        return self._owner.stats.get("route_startup")

    @property
    def storage_recovery(self) -> 'dict | None':
        return self._owner.stats.get("storage_recovery")

    @property
    def periodic_gc(self) -> 'dict | None':
        return self._owner.stats.get("periodic_gc")


class TransportStats(_StatsView):
    """Transport counters plus composed Link/System views, all reading one owner."""
    __slots__ = ("_link", "_system")

    def __init__(self, owner):
        super().__init__(owner)
        self._link = LinkStats(owner)
        self._system = SystemStats(owner)

    @property
    def link(self) -> LinkStats:
        return self._link

    @property
    def system(self) -> SystemStats:
        return self._system

    def to_dict(self) -> dict:
        """All stats, including unknown keys, unchanged values and original order."""
        return self._owner.stats.copy()

    @property
    def gga_parsed(self) -> int:
        return self._owner.stats.get("gga_parsed", 0)

    @property
    def crc_errors(self) -> int:
        return self._owner.stats.get("crc_errors", 0)

    @property
    def gga_parse_errors(self) -> int:
        return self._owner.stats.get("gga_parse_errors", 0)

    @property
    def gga_parse_us(self) -> int:
        return self._owner.stats.get("gga_parse_us", 0)

    @property
    def gga_parse_us_max(self) -> int:
        return self._owner.stats.get("gga_parse_us_max", 0)

    @property
    def gga_parse_us_avg(self) -> int:
        return self._owner.stats.get("gga_parse_us_avg", 0)

    @property
    def gga_parse_over_budget(self) -> int:
        return self._owner.stats.get("gga_parse_over_budget", 0)

    @property
    def queue_overflows(self) -> int:
        return self._owner.stats.get("queue_overflows", 0)

    @property
    def ble_drops(self) -> int:
        return self._owner.stats.get("ble_drops", 0)

    @property
    def ble_queue_overflows(self) -> int:
        return self._owner.stats.get("ble_queue_overflows", 0)

    @property
    def ble_notify_drops(self) -> int:
        return self._owner.stats.get("ble_notify_drops", 0)

    @property
    def ble_auth_failures(self) -> int:
        return self._owner.stats.get("ble_auth_failures", 0)

    @property
    def ble_tx_bytes(self) -> int:
        return self._owner.stats.get("ble_tx_bytes", 0)

    @property
    def ble_notify_errors(self) -> int:
        return self._owner.stats.get("ble_notify_errors", 0)

    @property
    def ble_notify_retries(self) -> int:
        return self._owner.stats.get("ble_notify_retries", 0)

    @property
    def ble_notify_timeouts(self) -> int:
        return self._owner.stats.get("ble_notify_timeouts", 0)

    @property
    def ble_queue_max(self) -> int:
        return self._owner.stats.get("ble_queue_max", 0)

    @property
    def nmea_tcp_drops(self) -> int:
        return self._owner.stats.get("nmea_tcp_drops", 0)

    @property
    def nmea_tcp_auth_failures(self) -> int:
        return self._owner.stats.get("nmea_tcp_auth_failures", 0)

    @property
    def nmea_tcp_rejected_full(self) -> int:
        return self._owner.stats.get("nmea_tcp_rejected_full", 0)

    @property
    def tcp_auth_failures(self) -> int:
        return self._owner.stats.get("tcp_auth_failures", 0)

    @property
    def tcp_client_queue_max(self) -> int:
        return self._owner.stats.get("tcp_client_queue_max", 0)

    @property
    def tcp_tx_bytes(self) -> int:
        return self._owner.stats.get("tcp_tx_bytes", 0)

    @property
    def tcp_queue_overflows(self) -> int:
        return self._owner.stats.get("tcp_queue_overflows", 0)

    @property
    def tcp_write_max_ms(self) -> int:
        return self._owner.stats.get("tcp_write_max_ms", 0)

    @property
    def tcp_write_errors(self) -> int:
        return self._owner.stats.get("tcp_write_errors", 0)

    @property
    def tcp_write_timeouts(self) -> int:
        return self._owner.stats.get("tcp_write_timeouts", 0)

    @property
    def tcp_queue_max(self) -> int:
        return self._owner.stats.get("tcp_queue_max", 0)

    @property
    def telemetry_drops(self) -> int:
        return self._owner.stats.get("telemetry_drops", 0)

    @property
    def uart_buffer_overflows(self) -> int:
        return self._owner.stats.get("uart_buffer_overflows", 0)

    @property
    def uart_buffer_peak_bytes(self) -> int:
        return self._owner.stats.get("uart_buffer_peak_bytes", 0)

    @property
    def uart_rx_reads(self) -> int:
        return self._owner.stats.get("uart_rx_reads", 0)

    @property
    def uart_rx_bytes(self) -> int:
        return self._owner.stats.get("uart_rx_bytes", 0)

    @property
    def uart_rx_available_max(self) -> int:
        return self._owner.stats.get("uart_rx_available_max", 0)

    @property
    def uart_rx_chunk_max(self) -> int:
        return self._owner.stats.get("uart_rx_chunk_max", 0)

    @property
    def uart_last_read_bytes(self) -> int:
        return self._owner.stats.get("uart_last_read_bytes", 0)

    @property
    def uart_last_read_duration_ms(self) -> int:
        return self._owner.stats.get("uart_last_read_duration_ms", 0)

    @property
    def uart_read_gap_ms(self) -> int:
        return self._owner.stats.get("uart_read_gap_ms", 0)

    @property
    def uart_read_gap_max_ms(self) -> int:
        return self._owner.stats.get("uart_read_gap_max_ms", 0)

    @property
    def uart_rx_rate_bytes_sec(self) -> int:
        return self._owner.stats.get("uart_rx_rate_bytes_sec", 0)

    @property
    def uart_rx_rate_max_bytes_sec(self) -> int:
        return self._owner.stats.get("uart_rx_rate_max_bytes_sec", 0)

    @property
    def uart_rx_rate_window_ms(self) -> int:
        return self._owner.stats.get("uart_rx_rate_window_ms", 0)

    @property
    def http_errors(self) -> int:
        return self._owner.stats.get("http_errors", 0)

    @property
    def http_requests(self) -> int:
        return self._owner.stats.get("http_requests", 0)

    @property
    def http_rejected_requests(self) -> int:
        return self._owner.stats.get("http_rejected_requests", 0)

    @property
    def http_connections_total(self) -> int:
        return self._owner.stats.get("http_connections_total", 0)

    @property
    def sse_streams(self) -> int:
        return self._owner.stats.get("sse_streams", 0)

    @property
    def sse_open(self) -> int:
        return self._owner.stats.get("sse_open", 0)

    @property
    def sse_evictions(self) -> int:
        return self._owner.stats.get("sse_evictions", 0)

    @property
    def sse_refusals(self) -> int:
        return self._owner.stats.get("sse_refusals", 0)

    @property
    def sse_write_timeouts(self) -> int:
        return self._owner.stats.get("sse_write_timeouts", 0)

    @property
    def sse_stream_errors(self) -> int:
        return self._owner.stats.get("sse_stream_errors", 0)

    @property
    def sse_frames(self) -> int:
        return self._owner.stats.get("sse_frames", 0)

    @property
    def sse_frame_bytes_max(self) -> int:
        return self._owner.stats.get("sse_frame_bytes_max", 0)

    @property
    def sse_tick_max_ms(self) -> int:
        return self._owner.stats.get("sse_tick_max_ms", 0)

    @property
    def sse_snapshot_errors(self) -> int:
        return self._owner.stats.get("sse_snapshot_errors", 0)

    @property
    def tracking_queue_overflows(self) -> int:
        return self._owner.stats.get("tracking_queue_overflows", 0)

    @property
    def tracking_write_errors(self) -> int:
        return self._owner.stats.get("tracking_write_errors", 0)

    @property
    def ble_last_notify_errno(self) -> 'int | None':
        return self._owner.stats.get("ble_last_notify_errno")

    @property
    def nmea_tcp_client_stats(self) -> 'list | None':
        return self._owner.stats.get("nmea_tcp_client_stats")

    @property
    def tcp_last_write_error(self) -> 'str | None':
        return self._owner.stats.get("tcp_last_write_error")

    @property
    def uart_last_buffer_overflow(self) -> 'dict | None':
        return self._owner.stats.get("uart_last_buffer_overflow")

    @property
    def uart_last_read_ticks_ms(self) -> 'int | None':
        return self._owner.stats.get("uart_last_read_ticks_ms")

    @property
    def nmea_last_crc_error(self) -> 'dict | None':
        return self._owner.stats.get("nmea_last_crc_error")
