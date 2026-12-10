# SPDX-License-Identifier: AGPL-3.0-only
"""Shared host-only authentication, benchmark lifecycle, and device-program builders.

This module has no firmware or private tools dependencies. Importing it never
opens a connection; device execution requires an explicit port at the caller.
"""
import asyncio
import getpass
import hashlib
import http.cookiejar
import json
import math
import os
import urllib.error
import urllib.request

EXPORT_TIMEOUT_S = 120  # Large benchmark stores may take two minutes to export.
CLEANUP_TIMEOUT_S = 60  # Prefix removal is short, but flash recovery can delay it.
CLEANUP_ATTEMPTS = 3  # Recover from USB re-enumeration after a failed benchmark.

class WifiControl:
    """Authenticated control without serial dependencies or stored credentials."""
    def __init__(self, host, port=80, code=None, timeout=10):
        if "://" in host:
            self.base = host.rstrip("/")
        elif ":" in host:
            self.base = "http://" + host.rstrip("/")
        else:
            self.base = "http://%s:%d" % (host, port)
        self.timeout = timeout
        self.code = code or os.environ.get("ESP_RTK_DEVICE_CODE") or getpass.getpass("Device code: ")
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}),
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        self.csrf = None

    def login(self):
        request = urllib.request.Request(self.base + "/api/session",
            json.dumps({"device_code": self.code}).encode(), {"Content-Type": "application/json"})
        with self.opener.open(request, timeout=self.timeout) as response:
            self.csrf = json.load(response)["csrf_token"]

    def request(self, path, method="GET", value=None, timeout=None):
        timeout = self.timeout if timeout is None else timeout
        if self.csrf is None:
            self.login()
        for attempt in range(2):
            headers = {"Content-Type": "application/json", "X-CSRF-Token": self.csrf}
            request = urllib.request.Request(self.base + path,
                None if value is None else json.dumps(value).encode(), headers, method=method)
            try:
                with self.opener.open(request, timeout=timeout) as response:
                    return response.status, response.read()
            except urllib.error.HTTPError as error:
                if error.code in (401, 403) and attempt == 0:
                    self.login()  # A planned reboot invalidates the old session.
                    continue
                if error.code == 404 and path == "/api/parallel-benchmark":
                    raise RuntimeError("Installed firmware has no WLAN benchmark API; no test was started.") from None
                if error.code == 409:
                    detail = json.load(error).get("message", "Benchmark refused.")
                    raise RuntimeError(detail) from None
                raise

    def json(self, path, method="GET", value=None):
        return json.loads(self.request(path, method, value)[1])

    def action(self, action, target=None, confirm=None, profile=None):
        values = {"action": action, "target_points": target, "confirm": confirm}
        if profile is not None:
            values["profile"] = profile
        return self.json("/api/parallel-benchmark", "DELETE" if action == "cleanup" else "POST",
                         values)

    def export(self, filename, target):
        # A large verified store may need more time before the first export byte.
        # Keep ordinary status/load requests on their existing ten-second limit.
        raw = self.request("/api/parallel-benchmark/export", timeout=EXPORT_TIMEOUT_S)[1]
        result = verify_export(raw, target)
        with open(filename + ".tmp", "wb") as output:
            output.write(raw)
        os.replace(filename + ".tmp", filename)
        return result


def _unique_json_object(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError("Duplicate export object key.")
        value[key] = item
    return value


def _reject_json_constant(_value):
    raise ValueError("Non-finite export value.")


def verify_export(raw, target):
    """Validate a complete export independently of the firmware's production cap.

    canonical_sha256 covers every data record, including metadata and the footer;
    points_sha256 remains available for comparisons with older diagnostic reports.
    """
    if type(target) is not int or target < 0:
        raise ValueError("Invalid export target.")
    digest, points_digest, canonical_digest = (hashlib.sha256() for _ in range(3))
    records = points = 0
    integrity = footer = False
    ids, projects, lines, profiles, line_counts, summary_counts = set(), set(), {}, set(), {}, {}

    def register_id(value):
        if not isinstance(value, str) or not value or len(value) > 80 or value in ids:
            raise ValueError("Invalid or duplicate export ID.")
        ids.add(value)
        return value

    schema = [None]

    def coordinate(value):
        if not isinstance(value, list) or len(value) != 3:
            raise ValueError("Invalid exported coordinate.")
        if schema[0] == 5:
            # Schema 5: exact integers in 1e-8 degrees and millimetres.
            if (any(type(item) is not int for item in value) or
                    not -18000000000 <= value[0] <= 18000000000 or
                    not -9000000000 <= value[1] <= 9000000000 or
                    not -20000000 <= value[2] <= 100000000):
                raise ValueError("Invalid exported coordinate.")
        elif (any(type(item) not in (int, float) or not math.isfinite(item) for item in value) or
                not -180 <= value[0] <= 180 or not -90 <= value[1] <= 90 or
                not -20000 <= value[2] <= 100000):
            raise ValueError("Invalid exported coordinate.")

    def measurement(value):
        if (not isinstance(value, dict) or
                any(value.get(key) is None for key in ("recorded_at", "fix_status", "satellites", "hdop", "quality"))):
            raise ValueError("Missing exported measurement.")
        for key in ("recorded_at", "satellites", "hdop", "correction_age_sec"):
            item = value.get(key)
            if item is not None and (type(item) not in (int, float) or not math.isfinite(item)):
                raise ValueError("Invalid exported measurement number.")
        if (not isinstance(value["fix_status"], str) or
                not isinstance(value["quality"], dict) or
                type(value["quality"].get("accepted")) is not bool):
            raise ValueError("Invalid exported measurement quality.")
        if value.get("profile_id") is not None and value["profile_id"] not in profiles:
            raise ValueError("Unknown exported measurement profile.")

    for line in raw.splitlines(keepends=True):
        value = json.loads(line, object_pairs_hook=_unique_json_object,
                           parse_constant=_reject_json_constant)
        if not isinstance(value, dict):
            raise ValueError("Invalid export record.")
        kind = value.get("record")
        if integrity:
            raise ValueError("Data after export integrity record.")
        if kind == "integrity":
            if (not footer or value.get("algorithm") != "sha256" or
                    type(value.get("records")) is not int or value["records"] != records or
                    value.get("content_sha256") != digest.hexdigest()):
                raise ValueError("Export integrity mismatch.")
            integrity = True
            continue
        if records == 0 and kind != "header":
            raise ValueError("Export header missing.")
        if footer:
            raise ValueError("Data after export footer.")
        if kind == "header":
            if (records or value.get("kind") != "survey_backup" or
                    type(value.get("schema_version")) is not int or
                    value["schema_version"] not in (2, 3, 4, 5) or
                    not isinstance(value.get("profiles", []), list)):
                raise ValueError("Invalid export header.")
            schema[0] = value["schema_version"]
            for profile in value.get("profiles", []):
                if (not isinstance(profile, dict) or not isinstance(profile.get("id"), str) or
                        not profile["id"] or profile["id"] in profiles or
                        not isinstance(profile.get("limits"), dict)):
                    raise ValueError("Invalid or duplicate exported profile.")
                profiles.add(profile["id"])
        elif kind == "project":
            project = value.get("project")
            if not isinstance(project, dict):
                raise ValueError("Invalid exported project.")
            projects.add(register_id(project.get("id")))
        elif kind == "line":
            metadata = value.get("line")
            if (value.get("project_id") not in projects or not isinstance(metadata, dict) or
                    metadata.get("state") not in ("recording", "paused", "finished") or
                    metadata.get("recording_mode", "survey") not in ("survey", "route")):
                raise ValueError("Invalid exported line or project reference.")
            line_id = register_id(metadata.get("id"))
            lines[line_id] = value["project_id"]
            line_counts[line_id] = 0
            summary = metadata.get("_summary")
            if summary is not None:
                if (not isinstance(summary, dict) or
                        type(summary.get("vertex_count")) is not int or summary["vertex_count"] < 0):
                    raise ValueError("Invalid exported line count.")
                summary_counts[line_id] = summary["vertex_count"]
        elif kind == "vertex":
            if (value.get("line_id") not in lines or
                    lines[value["line_id"]] != value.get("project_id")):
                raise ValueError("Invalid exported vertex references.")
            coordinate(value.get("coordinate"))
            measurement(value.get("measurement"))
            line_counts[value["line_id"]] += 1
        elif kind == "asset":
            point = value.get("point")
            if value.get("project_id") not in projects or not isinstance(point, dict):
                raise ValueError("Invalid exported asset or project reference.")
            register_id(point.get("id"))
            if point.get("line_id") is not None and lines.get(point["line_id"]) != value["project_id"]:
                raise ValueError("Invalid exported asset line reference.")
            coordinate(point.get("coordinate"))
            if point.get("projected_coordinate") is not None:
                coordinate(point["projected_coordinate"])
            measurement(point.get("measurement"))
        elif kind == "footer":
            active_project, active_line = value.get("active_project_id"), value.get("active_line_id")
            if (active_project is not None and active_project not in projects or
                    active_line is not None and
                    (active_line not in lines or lines[active_line] != active_project) or
                    type(value.get("auto_distance_m")) not in (int, float) or
                    not 0 <= value["auto_distance_m"] <= 100):
                raise ValueError("Invalid active export references.")
        else:
            raise ValueError("Unknown export record.")
        footer = kind == "footer"
        records += 1
        digest.update(line)
        canonical = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode() + b"\n"
        canonical_digest.update(canonical)
        if kind in ("vertex", "asset"):
            points += 1
            points_digest.update(canonical)
            if points > target:
                raise ValueError("Export point count exceeds target.")
    if (not integrity or points != target or
            any(line_counts[key] != count for key, count in summary_counts.items())):
        raise ValueError("Export incomplete or point count mismatch.")
    return {"points": points, "content_sha256": digest.hexdigest(),
            "canonical_sha256": canonical_digest.hexdigest(), "records": records,
            "points_sha256": points_digest.hexdigest()}


def _stream_auth_request(greeting, token):
    if b"AUTH REQUIRED" not in greeting:
        raise RuntimeError("Unexpected server response")
    if not token:
        raise RuntimeError("TCP stream token is required.")
    return ("AUTH %s\r\n" % token).encode("ascii")


def _check_stream_auth(reply):
    if b"OK AUTH" not in reply:
        raise RuntimeError("Authentication rejected")


def stream_auth(connection, token):
    """Authenticate a synchronous socket with the documented CRLF wire format."""
    connection.sendall(_stream_auth_request(connection.recv(128), token))
    _check_stream_auth(connection.recv(128))


async def stream_auth_async(reader, writer, token, timeout=5):
    """Authenticate asyncio streams using the same validation and wire format."""
    greeting = await asyncio.wait_for(reader.readline(), timeout)
    writer.write(_stream_auth_request(greeting, token))
    await writer.drain()
    _check_stream_auth(await asyncio.wait_for(reader.readline(), timeout))


def prefix_cleanup_body(prefix_name="p", *, prefix=None, extra_prefixes=(), strict=False, removed=None):
    """Build a device-side loop that removes only the selected filename prefixes."""
    if not prefix_name.isidentifier() or (removed is not None and not removed.isidentifier()):
        raise ValueError("cleanup variable names must be identifiers")
    if prefix is not None and (not isinstance(prefix, str) or not prefix):
        raise ValueError("cleanup prefix must be a nonempty string")
    condition = "n.startswith(%s)" % (prefix_name if prefix is None else repr(prefix))
    for prefix in extra_prefixes:
        if not isinstance(prefix, str) or not prefix:
            raise ValueError("cleanup prefixes must be nonempty strings")
        condition += " or n.startswith(%r)" % prefix
    lines = ["for n in list(os.listdir()):", " if " + condition + ":"]
    action = "os.remove(n)"
    if removed:
        action += ";%s.append(n)" % removed
    if strict:
        lines.append("  " + action)
    else:
        lines += ["  try:" + action, "  except OSError:pass"]
    return "\n".join(lines) + "\n"


def prefix_cleanup_program(prefix, *, extra_prefixes=()):
    """Build standalone prefix cleanup code without selecting or opening a device."""
    if not isinstance(prefix, str) or not prefix:
        raise ValueError("cleanup prefix must be a nonempty string")
    return "import os\np=%r\n" % prefix + prefix_cleanup_body(extra_prefixes=extra_prefixes)


def cleanup_function(prefix=None):
    """Build the shared clean() function used by synthetic device benchmarks."""
    return "def clean():\n" + "".join(" " + line + "\n"
                                         for line in prefix_cleanup_body(prefix=prefix).splitlines())


# Package modules bind their own limits, so each binding must be updated.
TRACKING_SET = """import sys
def _tset(n,v):
 for k in list(sys.modules):
  if k=='tracking' or k.startswith('tracking.'):
   m=sys.modules[k]
   if hasattr(m,n):setattr(m,n,v)
"""


SYNTHETIC_FIX = """{'lat':40.0,'lon':10.0,'alt':100.0,'lat_e8':4000000000,'lon_e8':1000000000,'alt_mm':100000,'qual':4,'fix_status_text':'RTK_FIXED','sats':24,'hdop':0.6,'correction_age_sec':0.5,'station_id':'SYNTHETIC','receiver_accuracy':{'source':'NMEA_GST','semi_major_sigma_m':0.02,'altitude_sigma_m':0.04}}"""


def run_benchmark(code, *, port, prefix=None, keep_data=False, timeout, wdt_timeout_ms,
                  name, cleanup_name="benchmark cleanup", runner=None):
    """Run a benchmark and remove its prefixed data after any failed run, including Ctrl-C.

    --keep-data suppresses cleanup. The original exception always propagates;
    cleanup failures do not hide it. The runner is injectable for host tests.
    """
    if runner is None:
        from rawrepl import with_retry
        runner = with_retry
    try:
        output = runner(lambda repl: repl.ex(code, timeout), port=port, attempts=1,
                        name=name, wdt_timeout_ms=wdt_timeout_ms)
        return json.loads(output.decode().strip().splitlines()[-1])
    except BaseException:
        if prefix is not None and not keep_data:
            try:
                cleanup = prefix_cleanup_program(prefix)
                runner(lambda repl: repl.ex(cleanup, CLEANUP_TIMEOUT_S), port=port,
                       attempts=CLEANUP_ATTEMPTS, name=cleanup_name)
            except BaseException:
                pass
        raise
