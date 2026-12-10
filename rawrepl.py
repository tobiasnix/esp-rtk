# SPDX-License-Identifier: AGPL-3.0-only
"""Serial Raw REPL primitives shared by the host tools.

Entering raw REPL stops the application with a soft reboot that skips main.py.
Input is drained without tcflush because some USB CDC drivers reject that call.
Device code errors are distinct from transport errors and are never retried."""
import os
import time
import sys

import serial

from espport import resolve_port, require_device_access


COMMAND_TIMEOUT_S = 15  # File operations normally finish within one Raw REPL round trip.
SOFT_REBOOT_TIMEOUT_S = 6  # USB CDC may disappear briefly during a soft reboot.
DEFAULT_ATTEMPTS = 5  # Recover from the short USB disconnects around board restarts.
RETRY_DELAY_S = 1.5  # Let the board finish its initial reboot before reconnecting.
PORT_WAIT_ATTEMPTS = 40  # Together with the interval, wait up to twenty seconds for USB.
PORT_WAIT_INTERVAL_S = 0.5
RESET_SETTLE_S = 0.5  # Give machine.reset time to disconnect before closing CDC.
DEFAULT_WDT_TIMEOUT_MS = 90000  # Bound an abandoned transfer's application downtime.


class DeviceError(RuntimeError):
    """An exception returned by device code; never safe to retry automatically."""


class TransportError(RuntimeError):
    """Raw REPL framing or timeout failure."""


class RawRepl:
    """Connection to the MicroPython board in the Raw-REPL."""

    def __init__(self, port=None, baud=115200, timeout=1):
        self.port = resolve_port(port)
        self.baud = baud
        self.timeout = timeout
        self.ser = None
        # Set by enter_raw(): True only when the soft-reboot banner was read, so
        # the application is known to be stopped (the fence drill requires it).
        self.soft_rebooted = False

    # --- Connection ---------------------------------------------------------

    def open(self):
        require_device_access()
        self.ser = serial.Serial(self.port, self.baud, timeout=self.timeout)
        return self

    def connect_raw(self):
        """Open the serial connection, enter raw REPL, and extend the watchdog deadline.

        Calling open() alone leaves the board in its current REPL mode."""
        self.open()
        self.enter_raw()
        self.defuse_wdt()
        return self

    def close(self):
        try:
            if self.ser:
                self.ser.close()
        except Exception:
            pass
        self.ser = None

    def leave_raw(self):
        """Leave Raw REPL (Ctrl-B), board continues in normal REPL."""
        try:
            self.ser.write(b"\x02")
        except Exception:
            pass

    # --- Basic operations ---------------------------------------------------

    def drain(self):
        """Discard pending input without using tcflush or reset_input_buffer."""
        previous_timeout = self.ser.timeout
        self.ser.timeout = 0.2
        while self.ser.read(256):
            pass
        self.ser.timeout = previous_timeout

    def read_until(self, expected, timeout=COMMAND_TIMEOUT_S):
        buf = b""
        deadline = time.time() + timeout
        while not buf.endswith(expected):
            c = self.ser.read(1)
            if c:
                buf += c
            elif time.time() > deadline:
                raise TransportError("Timeout; expected %r, last received %r"
                                   % (expected, buf[-80:]))
        return buf

    def start(self, cmd):
        """Submit code and consume its raw REPL acknowledgement."""
        self.ser.write(cmd.encode() + b"\x04")
        ack = self.ser.read(2)
        if ack != b"OK":
            raise TransportError("expected OK, received %r" % ack)

    def finish(self, timeout=COMMAND_TIMEOUT_S, *, stdout=b"", stdout_complete=False,
               error_timeout=None):
        """Collect stdout, device stderr, and the final prompt after start().

        A caller observing a ready marker can supply already-read stdout. If it
        consumed the stdout terminator too, stdout_complete avoids reading it twice.
        """
        if not stdout_complete:
            stdout += self.read_until(b"\x04", timeout)[:-1]
        error_timeout = timeout if error_timeout is None else error_timeout
        error = self.read_until(b"\x04", error_timeout)[:-1]
        if error:
            try:
                self.read_until(b">", error_timeout)
            except (TransportError, OSError, serial.SerialException):
                # Known device stderr must never become a retryable prompt failure.
                pass
            raise DeviceError(error.decode("utf-8", "replace"))
        self.read_until(b">", error_timeout)
        return stdout

    def read_to_marker(self, marker, timeout):
        """Return (stdout, completed) at a marker or the stdout terminator."""
        output = b""
        deadline = time.time() + timeout
        while not (output.endswith(marker) or output.endswith(b"\x04")):
            chunk = self.ser.read(1)
            if chunk:
                output += chunk
            if time.time() > deadline:
                error = TransportError("Timeout waiting for output marker %r" % marker)
                error.output = output
                raise error
        complete = output.endswith(b"\x04")
        return (output[:-1] if complete else output), complete

    def ex(self, cmd, timeout=COMMAND_TIMEOUT_S):
        """Execute code and return stdout, preserving the standard raw REPL framing."""
        self.start(cmd)
        return self.finish(timeout)

    def send_nowait(self, cmd):
        """Submit code without waiting for acknowledgement or output.

        Use this for reset and bootloader commands that disconnect the board."""
        self.ser.write(cmd.encode() + b"\x04")

    # --- Entering the raw REPL -----------------------------------------------------------

    def enter_raw(self):
        """The soft reboot stops the application and jumps over main.py.
        """
        self.soft_rebooted = False
        self.ser.write(b"\r\x03\x03")
        time.sleep(0.2)
        self.drain()
        self.ser.write(b"\r\x01")
        self.read_until(b"raw REPL; CTRL-B to exit\r\n>")
        try:
            self.ser.write(b"\x04")
            self.read_until(b"soft reboot\r\n", SOFT_REBOOT_TIMEOUT_S)
            self.soft_rebooted = True
            self.read_until(b"raw REPL; CTRL-B to exit\r\n>", SOFT_REBOOT_TIMEOUT_S)
        except RuntimeError:
            # If CDC briefly disappears, enter Raw REPL again.
            self.drain()
            self.ser.write(b"\r\x03\x03\r\x01")
            self.read_until(b"raw REPL; CTRL-B to exit\r\n>")

    def defuse_wdt(self, timeout_ms=DEFAULT_WDT_TIMEOUT_MS):
        """Extend the hardware watchdog deadline while the application is paused.

        The ESP32 watchdog cannot be disabled. The default deadline is 90 seconds;
        callers may select a longer deadline and long-running device loops may feed it.
        Without a final reset, the application remains unavailable until that deadline.
        Mark the eventual reset as planned so it does not count as a failed boot."""
        try:
            self.ex("from machine import WDT\nWDT(0, %d)\n" % timeout_ms)
        except Exception:
            pass
        self.mark_planned_reset()

    def mark_planned_reset(self):
        """Write the one-shot planned.reset marker consumed by the next boot."""
        try:
            self.ex("f=open('planned.reset','w')\nf.write('1')\nf.close()")
        except Exception:
            pass

    def reset_board(self):
        """Restart the application immediately and mark the reset as planned.

        A developer reset must not increment the application's failed-boot counter.
        Otherwise the board remains in REPL until the configured watchdog deadline."""
        self.mark_planned_reset()
        try:
            self.send_nowait("import machine\nmachine.reset()")
            time.sleep(RESET_SETTLE_S)
        except Exception:
            pass


def with_retry(operation, port=None, attempts=DEFAULT_ATTEMPTS, pause=RETRY_DELAY_S, name="action",
               restart=True, wdt_timeout_ms=DEFAULT_WDT_TIMEOUT_MS):
    """Run operation(repl), retrying transport failures on the selected serial port.

    Every attempt enters raw REPL and extends the watchdog deadline. DeviceError
    and caller errors propagate immediately. A successful operation restarts the
    application unless restart=False, which leaves it paused in the normal REPL.
    The serial connection closes after every attempt, including failed operations."""
    repl = RawRepl(port)
    for attempt in range(1, attempts + 1):
        try:
            repl.open()
            repl.enter_raw()
            repl.defuse_wdt(wdt_timeout_ms)
            result = operation(repl)
            if restart:
                repl.reset_board()
            else:
                repl.leave_raw()
            return result
        except (TransportError, OSError, serial.SerialException) as e:
            print("%s: attempt %d/%d failed: %s"
                  % (name, attempt, attempts, e), file=sys.stderr)
            if attempt == attempts:
                raise
        finally:
            repl.close()
        time.sleep(pause)
        # Keep the original selection while the device node returns after reboot.
        for _ in range(PORT_WAIT_ATTEMPTS):
            if os.path.exists(repl.port):
                break
            time.sleep(PORT_WAIT_INTERVAL_S)
