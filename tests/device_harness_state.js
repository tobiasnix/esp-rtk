// SPDX-License-Identifier: AGPL-3.0-only
"use strict";
const assert = require("assert");

function allowsRequest(method, path, mutate) {
  return ["GET", "HEAD", "OPTIONS"].includes(method) ||
    (path === "/api/session" && ["POST", "DELETE"].includes(method)) || (mutate && method === "PUT" && ["/api/tcp-auth", "/api/measurement-gate"].includes(path));
}

async function withDeviceState(request, mutate, check) {
  if (!mutate) return check({ enabled: false });
  const tracking = await request("/api/tracking");
  if (!tracking.measurement_progress || tracking.measurement_progress.active !== false || tracking.active_line_id) {
    throw new Error("Device must be idle before mutating acceptance checks");
  }
  const initialGate = await request("/api/measurement-gate");
  const initialTcp = await request("/api/tcp-auth");
  assert(initialGate.values && typeof initialTcp.required === "boolean", "Cannot snapshot device settings");
  let gateTouched = false, tcpTouched = false, failed = null, result;
  const state = {
    enabled: true,
    gate: initialGate.values,
    tcp: initialTcp,
    setGate(values) {
      gateTouched = true; // A lost answer can follow a committed write.
      return request("/api/measurement-gate", { method: "PUT", body: values });
    },
    setTcp(required) {
      tcpTouched = true;
      return request("/api/tcp-auth", { method: "PUT", body: { required } });
    },
  };
  try {
    result = await check(state);
  } catch (error) {
    failed = error;
  } finally {
    const restores = [];
    // Independent attempts: a failed restore must not prevent the other one.
    if (gateTouched) restores.push(Promise.resolve().then(() => request("/api/measurement-gate", { method: "PUT", body: initialGate.values })));
    if (tcpTouched) restores.push(Promise.resolve().then(() => request("/api/tcp-auth", { method: "PUT", body: { required: initialTcp.required } })));
    const restored = await Promise.allSettled(restores);
    const errors = restored.filter(item => item.status === "rejected").map(item => item.reason);
    if (!errors.length) {
      try {
        if (gateTouched) assert.deepStrictEqual((await request("/api/measurement-gate")).values, initialGate.values);
        if (tcpTouched) assert.strictEqual((await request("/api/tcp-auth")).required, initialTcp.required);
      } catch (error) { errors.push(error); }
    }
    if (errors.length) throw new AggregateError([...(failed ? [failed] : []), ...errors], "Device state restoration failed");
  }
  if (failed) throw failed;
  return result;
}

module.exports = { allowsRequest, withDeviceState };
