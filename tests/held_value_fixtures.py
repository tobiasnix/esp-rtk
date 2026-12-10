# SPDX-License-Identifier: AGPL-3.0-only
"""Shared fixtures for the #111 held value tests; no test discovery or device access."""

# D12 registry (src/25-fix-gate.js) with the helpers its tests read, for ui_fixtures.run_gate_node.
HOLD_PREFIXES = ("const FIX_STALE_AFTER_MS=", "const liveHold=", "let holdEpoch=", "function fixFreshness(", "function liveHoldClean(",
                 "function liveHoldReset(", "function holdValue(", "function liveAccuracyNow(",
                 "function holdLiveMetrics(", "function liveMetricModel(", "function fixLonLat(", "const trText=",
                 "const formatAge=", "function heldValueAge(", "function metricStates(", "function measurementApproved(",
                 "function startLineVerdict(", "function noteLiveAnswer(", "function pillGate(",
                 "const LINK_SYMBOL=", "function liveLinkState(", "const LIVE_DELAYED_MS=")
HOLD_EXPORTS = ("liveHold", "liveHoldReset", "holdValue", "liveAccuracyNow", "holdLiveMetrics", "liveMetricModel",
                "heldValueAge", "metricStates", "measurementApproved", "startLineVerdict", "noteLiveAnswer", "pillGate",
                "liveLinkState", "fixIsUsable", "fmt", "FIX_STALE_AFTER_MS",
                "get holdEpoch(){return holdEpoch;}")
