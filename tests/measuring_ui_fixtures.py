# SPDX-License-Identifier: AGPL-3.0-only
"""Shared pure measuring presentation model runner; never imports a test suite."""
import json
from pathlib import Path
import subprocess
from ui_fixtures import NODE, app_function_source

ROOT=Path(__file__).resolve().parents[1]
MODEL_PREFIXES=("const tr=","const trText=","const fmt=","const formatClock=","const fixLabel=",
                "const LIVE_WIRE_REASONS=","const measuringText=","const measuringNumber=",
                "const measuringCount=","function measurementTimeText(","function measurementRows(",
                "function measurementOwnRefusal(","function measurementReasonLabels(","function measurementLastReject(","function measurementReason(")


def model_run(body):
    code="\n".join(app_function_source(prefix) for prefix in MODEL_PREFIXES)
    script="globalThis.RtkI18n=require('./i18n.js');const localText=v=>v,fieldError=e=>e.message;\n"+code+"\n"+body
    return json.loads(subprocess.check_output([NODE,"-e",script],cwd=ROOT,text=True))
