# Contributing to ESP-RTK

## Release model

Development happens in a private upstream repository. This public repository
receives one commit per release, produced by an export step that copies the
released tree across. There is no direct history here to rebase onto.

Pull requests are still welcome. A pull request is reviewed here, applied as a
patch in the private upstream, and appears in this repository with the next
release commit — so do not expect your commit itself to show up; expect its
effect to show up once a release is exported.

## Setup

You need Python 3 and Node.js 22. Install the host-side test and tooling
dependencies with:

```sh
python3 -m pip install -r requirements-dev.txt
```

`requirements-dev.txt` includes the host tools and pins PyYAML,
littlefs-python, and Ruff. YAML and LittleFS power-cut tests run in full,
and CI uses the same dependencies. Without littlefs-python the LittleFS
power-cut and read-budget tests skip themselves, so
`tests/test_littlefs_preflight.py` fails the run instead; a lane that only
checks the web front end under a plain system Python sets `ESP_RTK_LANE=1`
to skip that preflight (and with it the LittleFS proofs). The opt-out does not
apply when the `CI` environment variable is set. For host tools alone, install `requirements.txt`. BLE benchmark
load additionally needs the optional `bleak` package. Release tools also use
external `git` and `gh` commands.

Node runs JavaScript host tests and syntax checks; no `npm install` step is
required.

The parser proof of the app build (`tests/test_fallback_parser.py`, see
`push.render_app_js`) also needs the JavaScript parser Acorn 8, resolvable as
`require("acorn")`: on Debian and Ubuntu install the package `node-acorn`.
Without it that test fails; it never skips. CI installs the pinned `acorn@8.8.1`
with npm and puts it on `NODE_PATH` before the tests run.

## Running the tests

The complete host suite uses the standard MicroPython 1.28.0 Unix build for
native storage tests. Set `ESP_RTK_MICROPYTHON` to its executable before
running the suite.

The full test suite runs on the host, without any hardware attached:

```sh
ESP_RTK_NO_DEVICE=1 PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests
```

Lint tracked Python files with the same F/E9 gate as CI:

```sh
git ls-files -z -- '*.py' | xargs -0 -r python3 -m ruff check --no-cache
```

A single test module can be run from inside `tests/`; its compatibility fixture
sets the repository import path:

```sh
cd tests && ESP_RTK_NO_DEVICE=1 PYTHONDONTWRITEBYTECODE=1 python3 -m unittest test_ui -v
```

## Language policy

Code, comments, and commit messages are English. `tests/test_language_policy.py`
enforces this: it rejects German identifiers and German prose in the firmware
and web sources.

User-facing text is the one exception, and it is not hardcoded into the pages.
UI messages go through `i18n.js`, with dictionaries keyed by a `namespace.name`
string such as `"action.save"`. English and German live in `i18n/`. Polish
uses the local `i18n-pl.json` catalogue, with the sign-in subset also in
`i18n/97-pl-login.js` so that login does not load the full catalogue. Markup emitted by `web.py` references a string by its
key with a `data-i18n="..."` attribute, and the current field app
(`app.js`) looks a key up at render time with `tr("ui.some_key",
"fallback text")`. Neither reads well with a literal string hardcoded in
place of the key, so add new UI text to all three dictionaries and preserve interpolation keys.

## UI string contracts

`tests/test_ui.py` checks the web interface at the level of what a user or an
integrator can observe: that dictionaries define the same keys, that pages
do not inline styles or scripts that would violate
the Content Security Policy, and that the product is named ESP-RTK
consistently (an old product name must never reappear). Any change to a page,
a translation key, or the navigation should keep these tests passing, and add
to them where the new behaviour is not already covered.

## Building the field app

`app.js` is build output. **Never edit it directly.** The sources are the
files `src/NN-name.js`; `push.py` concatenates them in file-name order (the
two-digit prefix is the slot) into one shared IIFE, so the result is a single
script. Slot 95 is reserved for the stakeout code and `99-boot.js` always
comes last. After changing a source, rebuild and commit `src/`, `app.js` and
`app.js.gz` together:

```sh
python3 push.py . --build-only          # writes app.js and the .gz copies
python3 push.py . --build-only --check  # writes nothing; exit 1 if stale (as in CI)
```

`tests/test_build.py` and the CI step run the same check, so a direct edit of
`app.js` or a forgotten rebuild fails there.

## Browser acceptance

The Playwright mock-browser suites run with one command, locally and in CI:

```sh
python3 tests/browser_acceptance.py --install   # once: pinned Playwright + Chromium
python3 tests/browser_acceptance.py             # all suites
python3 tests/browser_acceptance.py --list      # suite names
python3 tests/browser_acceptance.py --suite NAME
```

On a fresh Linux machine add `--with-deps` to `--install` to install the
system libraries (needs root). The Playwright version is pinned in the runner.
The runner builds the app first and writes the UI shell to a temporary file
(`--html PATH` keeps it).

## Deploying to a board

`push.py` builds `app.js` and the `.gz` copies first, then transfers only the
files listed in its `BOARD_FILES` allowlist to a connected board over the
serial port, verifies every write by SHA-256, and restarts the board:

```sh
python3 push.py . /dev/ttyACM0
```

Files that are already identical on the board are always skipped
(`--skip-unchanged` is deprecated, accepted with a warning for one release), and `assets.py` is written
last, so an interrupted push can simply be repeated. Unknown options are
rejected with exit code 2 instead of being ignored.

After changing any JavaScript or CSS file, raise `ASSET_VERSION` in
`assets.py` — the device caches those files long-term and immutably, and
browsers will otherwise keep serving the old version. As a safety net, when a
checkout is pushed `push.py` aborts if browser assets changed but the
`ASSET_VERSION` equals the one on the board. Pass
`--allow-stale-asset-version` only for development builds. Pushes of a single
file or of a folder without `src/` (such as backups) are not checked.

## Host tools

Public host commands and libraries stay in the flat repository root. Firmware
files are listed in `push.BOARD_FILES`; host files are listed in
`push.HOST_TOOLS`. A test requires every tracked root Python file to have
exactly one owner. Development helpers in `tools/` are private and are excluded
from public releases.

| File | Purpose |
|---|---|
| `push.py` | Build and upload the current checkout with an explicit port. |
| `pull.py` | Download a complete filesystem snapshot with an explicit port. |
| `mpexec.py` | Execute a specified Raw REPL program. |
| `nmea.py` | Read receiver NMEA while the application is paused. |
| `monitor.py` | Observe the running application's serial output. |
| `status.py` | Read authenticated HTTP status. |
| `stream.py` | Read the authenticated NMEA TCP stream. |
| `espport.py` | List supported serial devices or print the preferred node. |
| `rawrepl.py` | Shared guarded Raw REPL transport library. |
| `hostlib.py` | Shared authentication, benchmark lifecycle and device-program helpers. |
| `device_tracking_benchmark.py` | Synthetic append and storage scaling benchmark. |
| `device_tracking_realtime_benchmark.py` | Synthetic one-point-per-second latency benchmark. |
| `device_export_benchmark.py` | Compare synthetic backup and GeoJSON export costs. |
| `device_nmea_benchmark.py` | Measure the NMEA, gate and RTCM hot paths. |
| `parallel_tracking_test.py` | Run the combined receiver and client qualification. |

Each command supports `--help` without accessing a device. Run a checkout's
own `push.py` when uploading its sources: an uploader refuses another folder
containing `.git`, `tests/`, or `push.py` before serial access. A raw board
snapshot remains a tree transfer with an explicit port and `--yes`. Build-only
checks can inspect other source folders without opening a port.

## Host tool device safety

Raw REPL pauses the application, writes `planned.reset`, and normally restarts
the board. Supply a serial port explicitly, or use the literal `auto` to opt
into discovery. `monitor.py` and `espport.py` retain automatic discovery;
monitoring an explicit port keeps using that path across reconnects.
`--help` on every host tool avoids serial and network access.

```sh
python3 pull.py /dev/ttyACM0 ./backups/pre-deploy
python3 pull.py /dev/ttyACM0                 # default: backup/ beside pull.py
python3 mpexec.py "print('ready')" /dev/ttyACM0
python3 nmea.py /dev/ttyACM0 --filter GGA,GST
python3 push.py . auto
python3 push.py . /dev/ttyACM0 --wdt-timeout 1800
python3 push.py ./backups/pre-deploy /dev/ttyACM0 --yes --wdt-timeout 1800
python3 tools/device_fs_probes.py --port /dev/ttyACM0 powercut-arm write_flush --yes
python3 tools/gst_cycle.py --host 192.168.4.1 --yes
python3 parallel_tracking_test.py arm 5000 --port /dev/ttyACM0 --yes
```

Non-build folder pushes require `--yes`, as do power-cut arming, GST cycling,
and parallel benchmark `arm`, `run`, and `stop`. Serial benchmark drivers require
`--port PORT`; the network probe uses `--device-port PORT`. `--keep` leaves the
application stopped. `mpexec.py --nowait` rejects `--keep` and `--timeout`.
A longer push watchdog extends the time the board can remain unavailable if
the tool stops; the default is 90 seconds. No monkeypatch wrapper is needed.

Pull streams each file to a temporary local file, checks its advertised size,
and then replaces the destination. An existing file of equal size is always
read again. This checks transfer completeness; it does not make a live backup
an atomic snapshot of the filesystem. Pull feeds its ten-minute watchdog on
every downloaded chunk, so large backups can exceed ten minutes in total.
Successful pulls restart the application by default. With `--keep`, or if a
pull fails or is interrupted after entering Raw REPL, the serial connection
closes and the application stays paused until the watchdog resets the board
(up to ten minutes after the last chunk). Transport failures are retried first;
no automatic reset is sent after a final failure.

Host tests import `tests/host_fakes.py`, which sets `ESP_RTK_NO_DEVICE=1`.
Raw REPL and monitor refuse every serial open while that variable is set;
tests that need a transport substitute a fake explicitly. CI also sets the
variable. Device code exceptions are returned once; only transport failures
are retried. A transport failure can occur after a command began executing,
so arbitrary commands should still tolerate interruption.

Use exit 0 for success, 1 for an unsuccessful result, and 2 for invalid usage;
print diagnostics on stderr. Argument errors use exit 2; operational failures,
rejected device code,
failed transfer verification, and unsuccessful measurements use exit 1.
`status.py --once` returns 1 when unreachable and 0 after a successful read.
Reports and device output stay on stdout; diagnostics use stderr. Input-file
errors in the offline report tools use exit 2.
CLI scripts are executable as well as callable with `python3`; library
modules have no shebang.

## Never attach credentials or diagnostic exports with real positions

Wi-Fi passwords, NTRIP credentials, device codes, BLE passkeys, stream
tokens, configuration backups, support packages, and field-diagnostic exports
can all contain real secrets or real measured positions. Do not attach any of
them — or logs that quote them — to an issue, a pull request, or a comment.

Before reporting a problem, read
[docs/known-limitations.md](docs/known-limitations.md) for what is already
known about credential handling and data on the device, and
[docs/field-diagnostics.md](docs/field-diagnostics.md) for what a field
diagnostic export contains and how to share one privately if a maintainer
asks for it. If you find a security issue rather than a bug, see
[SECURITY.md](SECURITY.md) instead of opening a public issue.
