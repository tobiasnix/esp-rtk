#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Locate the ESP32-S3 serial port through stable ``/dev/serial/by-id`` links.

The kernel node may change after a reset or ROM-download transition. Native
USB CDC and the external UART bridge are supported; the inactive GNSS-board
CP2102N interface is intentionally ignored. Native USB is preferred.
"""
import argparse
import os, glob, sys

BY_ID = "/dev/serial/by-id"
# Discovery preference, from native USB to an external UART bridge.
MARKERS = ("Espressif_Systems_Espressif_Device",
           "Espressif_USB_JTAG_serial_debug_unit",
           "1a86_USB_Single_Serial")


def find_ports():
    """Return all candidates as (by-id path, device node), preferred first."""
    out = []
    for marker in MARKERS:                 # by preference, non-alphabetical
        for link in sorted(glob.glob(os.path.join(BY_ID, "*"))):
            name = os.path.basename(link)
            if marker in name:
                out.append((link, os.path.realpath(link)))
    return out


def port_kind(link):
    """Describe the interface represented by a stable USB link."""
    if "JTAG" in link:
        return "Download mode"
    if "1a86" in link:
        return "UART bridge (COM)"
    return "MicroPython (native USB)"


class PortNotFound(RuntimeError):
    """Explicit automatic discovery found no usable board."""


class DeviceAccessDisabled(RuntimeError):
    """Serial access was disabled by the host-test environment."""


def require_device_access():
    """Fail before opening a serial port in host-only runs."""
    if os.environ.get("ESP_RTK_NO_DEVICE") == "1":
        raise DeviceAccessDisabled("Device access disabled by ESP_RTK_NO_DEVICE=1")


def resolve_port(explicit=None, quiet=False, allow_auto=False):
    """Resolve an explicit port, or discover only after an explicit auto request."""
    if explicit and explicit != "auto":
        return explicit
    if explicit != "auto" and not allow_auto:
        raise ValueError("An explicit serial port is required (use auto to request discovery)")
    found = find_ports()
    if not found:
        raise PortNotFound("No ESP32-S3 found. Available in %s:\n  %s"
                 % (BY_ID, "\n  ".join(os.listdir(BY_ID)) if os.path.isdir(BY_ID) else "(none)"))
    link, node = found[0]
    if len(found) > 1 and not quiet:
        print("Multiple candidates; using %s" % node, file=sys.stderr)
    if not quiet:
        print("Port: %s (%s)" % (node, port_kind(link)), file=sys.stderr)
    return node


def _main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--node", action="store_true", help="print the preferred device node")
    args = parser.parse_args(argv)
    if args.node:
        print(resolve_port("auto", quiet=True))
    else:
        for link, node in find_ports():
            print("%-12s %s -> %s" % (port_kind(link), os.path.basename(link), node))


def main(argv=None):
    try:
        result = _main(argv)
        return 0 if result is None else result
    except (RuntimeError, OSError, ValueError) as exc:
        print("espport failed: %s" % exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
