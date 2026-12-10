# SPDX-License-Identifier: AGPL-3.0-only
"""Device-harness write guards and restoration, exercised without a device."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import unittest


@unittest.skipUnless(shutil.which("node"), "Node is required")
class TestDeviceHarness(unittest.TestCase):
    def test_host_lock_blocks_the_harness_before_loading_browser_or_connecting(self):
        environment = dict(os.environ, ESP_RTK_NO_DEVICE="1", RTK_DEVICE_URL="http://127.0.0.1:9",
                           RTK_DEVICE_CODE="synthetic")
        result = subprocess.run([shutil.which("node"), "tests/device_v2_acceptance.js"],
                                cwd=Path(__file__).resolve().parents[1], env=environment,
                                text=True, capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("ESP_RTK_NO_DEVICE blocks device acceptance", result.stderr)

    def test_read_only_idle_guards_and_failure_restoration(self):
        script = r'''
const assert = require("assert");
const {allowsRequest, withDeviceState} = require("./tests/device_harness_state.js");
for (const method of ["POST", "PUT", "DELETE", "PATCH"])
  assert.strictEqual(allowsRequest(method, "/api/tracking", false), false);
assert(allowsRequest("GET", "/api/tracking", false));
assert(allowsRequest("POST", "/api/session", false));
assert(allowsRequest("DELETE", "/api/session", false));
assert.strictEqual(allowsRequest("PUT", "/api/session", false), false);
assert.strictEqual(allowsRequest("POST", "/api/tracking", true), false);
assert(allowsRequest("PUT", "/api/measurement-gate", true));
function fixture(required, active = false, line = null) {
  const initial = {gate: {max_hdop: 2, required_fix: "DGPS"}, required};
  const current = structuredClone(initial), calls = [];
  const request = async (path, options = {}) => {
    const method = options.method || "GET";
    calls.push([method, path]);
    if (path === "/api/tracking") return {measurement_progress: {active}, active_line_id: line};
    if (path === "/api/measurement-gate") {
      if (method === "PUT") current.gate = structuredClone(options.body);
      return {values: structuredClone(current.gate)};
    }
    if (method === "PUT") current.required = options.body.required;
    return {required: current.required};
  };
  return {initial, current, calls, request};
}
(async () => {
  const read = fixture(true);
  await withDeviceState(read.request, false, async state => assert.strictEqual(state.enabled, false));
  assert.deepStrictEqual(read.calls, []);
  const busy = fixture(true, true);
  await assert.rejects(withDeviceState(busy.request, true, async () => assert.fail("busy callback ran")), /idle/);
  assert(busy.calls.every(([method]) => method === "GET"));
  const openLine = fixture(true, false, "synthetic-line");
  await assert.rejects(withDeviceState(openLine.request, true, async () => assert.fail("busy callback ran")), /idle/);
  assert(openLine.calls.every(([method]) => method === "GET"));
  for (const required of [false, true]) {
    for (const failure of [false, true]) {
      const device = fixture(required);
      const run = withDeviceState(device.request, true, async state => {
        await state.setTcp(!required);
        await state.setGate({max_hdop: 1, required_fix: "RTK_FIXED"});
        if (failure) throw new Error("injected after gate PUT");
      });
      if (failure) await assert.rejects(run, /injected/); else await run;
      assert.deepStrictEqual(device.current, device.initial);
      assert(!device.calls.some(([, path]) => path.includes("cancel")));
    }
  }
  const lost = fixture(false);
  let lose = true;
  const request = async (path, options = {}) => {
    const result = await lost.request(path, options);
    if (lose && path === "/api/measurement-gate" && options.method === "PUT") {
      lose = false;
      throw new Error("answer lost after commit");
    }
    return result;
  };
  await assert.rejects(withDeviceState(request, true, state => state.setGate({max_hdop: 1})), /answer lost/);
  assert.deepStrictEqual(lost.current, lost.initial);
  const failedRestore = fixture(true), restored = [];
  const restoreRequest = async (path, options = {}) => {
    if (options.method === "PUT" && options.body.max_hdop === 2) {
      restored.push("gate"); throw new Error("gate restoration failed");
    }
    if (options.method === "PUT" && options.body.required === true) restored.push("tcp");
    return failedRestore.request(path, options);
  };
  await assert.rejects(withDeviceState(restoreRequest, true, async state => {
    await state.setTcp(false); await state.setGate({max_hdop: 1});
  }), /restoration failed/);
  assert.deepStrictEqual(restored, ["gate", "tcp"]);
  console.log(JSON.stringify({passed: true}));
})().catch(error => { console.error(error); process.exitCode = 1; });
'''
        result = subprocess.run([shutil.which("node"), "-e", script],
                                cwd=Path(__file__).resolve().parents[1],
                                text=True, capture_output=True, check=True)
        self.assertEqual(json.loads(result.stdout), {"passed": True})


if __name__ == "__main__":
    unittest.main()
