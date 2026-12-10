# SPDX-License-Identifier: AGPL-3.0-only
"""Shared fixtures for config identity; no test discovery or device access."""

import support  # noqa: F401 - initializes host paths and MicroPython fakes
from host_fakes import temporary_directory
import asyncio
import errno
import json
import os
import unittest
from unittest import mock
from support import cfg, state, web
from http_request_fixtures import FakeHttpWriter

APPLY_ID = "0123456789abcdef"


DISPATCHER_LINES = 241


def eio_for(real, path):
    """A stand-in for os.remove/os.rename that fails with EIO for one source path."""
    def call(source, *args):
        if source == path:
            raise OSError(errno.EIO, "EIO")
        return real(source, *args)
    return call


class _IdentityCase(unittest.TestCase):
    """A device with Wi-Fi "Old" in a temporary directory (as TestTransactionalConfiguration)."""

    def setUp(self):
        self.cwd = os.getcwd()
        self.tmp = temporary_directory(self, prefix="esp-rtk-23c-")
        os.chdir(self.tmp)
        self.saved = dict(cfg.CONFIG)
        self.saved_access_state = state.app.stats.get("access_state")
        state.app.stats["access_state"] = "ONLINE"
        cfg._ROLLBACK_OPEN, cfg._ROLLBACK_CODE, cfg._STAGING_UNRECOVERED = False, None, False
        cfg._STAGING_LOG.reset()
        cfg._CONFIG_FILE_PROTECTED = False
        cfg.discard_staged_config()
        cfg.CONFIG["wifi_ssid"] = "Old"
        cfg.CONFIG["wifi_pass"] = "legacy-password"
        cfg.save_config()
        self.boot = None

    def tearDown(self):
        cfg.CONFIG.clear()
        cfg.CONFIG.update(self.saved)
        cfg._ROLLBACK_OPEN, cfg._ROLLBACK_CODE, cfg._STAGING_UNRECOVERED = False, None, False
        cfg.set_task_reloader(None)
        cfg.discard_staged_config()
        state.app.stats["access_state"] = self.saved_access_state
        cfg._CONFIG_FILE_PROTECTED = False
        del cfg.CONFIG_WARNINGS[:]
        os.chdir(self.cwd)

    def write_json(self, path, data):
        with open(path, "w") as fh:
            json.dump(data, fh)

    def result_file(self):
        with open(cfg.CONFIG_RESULT_FILE) as fh:
            return json.load(fh)

    def restart(self, boot_id):
        """Simulate a new boot with boot_id: a patched BOOT_ID, then load_config()."""
        if self.boot is None:
            self.addCleanup(lambda: self.boot.stop())
        else:
            self.boot.stop()
        self.boot = mock.patch.object(cfg, "BOOT_ID", boot_id)
        self.boot.start()
        cfg.load_config()

    def armed(self):
        """Staged wifi_ssid "New" applied with APPLY_ID, then a restart into boot feedbeef."""
        cfg.stage_config({"wifi_ssid": "New"})
        self.assertTrue(cfg.apply_staged_config(apply_id=APPLY_ID))
        self.restart("feedbeef")

    def call(self, handler, path, method="POST", query="", body=b""):
        """(status, body) of one request; the restart is mocked and never scheduled."""
        writer = FakeHttpWriter()
        with mock.patch.object(web, "_admin_allowed", return_value=True), \
                mock.patch.object(web, "do_soft_reboot_deferred", mock.Mock(return_value="reboot")), \
                mock.patch.object(web.asyncio, "create_task") as create_task, \
                mock.patch.object(web.app, "reevaluate_gate"):
            asyncio.run(handler(writer, path, method, query, body, False, {}))
        self.create_task = create_task
        head, _sep, answer = bytes(writer.data).partition(b"\r\n\r\n")
        return int(head.split(b" ", 2)[1]), json.loads(answer)


__all__ = [
    'APPLY_ID',
    'DISPATCHER_LINES',
    '_IdentityCase',
    'eio_for',
]
