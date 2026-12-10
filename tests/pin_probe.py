# SPDX-License-Identifier: AGPL-3.0-only
"""Runtime oracle for the source pins: run the assembled app bundle in Node; no test discovery.

The bundle is built exactly as push.py builds app.js, without the last step (the indent strip, which
tests/test_indent_strip.py proves token-neutral). Before its IIFE closes, a test-only
export hands the final bindings to the probe, which then reports:

* for every pinned function, class and object member (found by the names its pin key spells,
  never through the static lexer): Function.prototype.toString() of the runtime value (an
  accessor or a missing member is reported as such), whose digest must equal the pin;
* for every binding listed under a fixture's "runtime_values": a canonical serialisation
  (sorted keys, Sets and Maps as sorted arrays, functions as their source, frozen flags)
  whose digest must equal the pinned one;
* behavioural results of the gate, latch, accuracy window and feedback ranks.

The sandbox is fail-closed: only the browser globals in BROWSER_GLOBALS exist (as inert
stubs); any other free name throws a ReferenceError, and eval/Function are the real ones of
the evaluation realm.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

from source_pins import ROOT, PinError, pin_source

sys.path.insert(0, str(ROOT))
import host_fakes  # noqa: E402,F401 - blocks real serial access before push is imported
import push  # noqa: E402
from ui_fixtures import NODE  # noqa: E402

FIXTURES = ("m3_measure_protected.json", "m3_measuring_protected.json", "m3_why_protected.json")

# The browser globals the bundle touches while it loads (derived by removing each one until the
# load fails; one per line). Everything else is a ReferenceError. Standard JavaScript built-ins
# (including the real eval and Function) come from the evaluation realm itself.
BROWSER_GLOBALS = (
    "AbortController",
    "MutationObserver",
    "Node",
    "addEventListener",
    "clearInterval",
    "clearTimeout",
    "document",
    "getComputedStyle",
    "history",
    "innerHeight",
    "localStorage",
    "location",
    "performance",
    "scrollTo",
    "scrollY",
    "setInterval",
)

PROBE = r"""
"use strict";
const fs=require("fs"),vm=require("vm");
const input=JSON.parse(fs.readFileSync(0,"utf8"));
const stub=()=>{const fn=function(){};return new Proxy(fn,{get(target,key){if(key===Symbol.toPrimitive)return hint=>hint==="number"?0:"";
 if(key==="then"||typeof key==="symbol"&&key!==Symbol.iterator)return undefined;if(key===Symbol.iterator)return function*(){};if(key==="length")return 0;return stub();},
 set(){return true;},apply(){return stub();},construct(){return stub();},has(){return true;}});};
const real={console,performance:{now:()=>1000},setTimeout:()=>0,clearTimeout(){},setInterval:()=>0,clearInterval(){},
 queueMicrotask:()=>{},AbortController,AbortSignal,URL,URLSearchParams,TextEncoder,TextDecoder,structuredClone,
 innerHeight:800,innerWidth:400,scrollY:0,devicePixelRatio:1};
const sandbox={};for(const name of input.globals)sandbox[name]=Object.prototype.hasOwnProperty.call(real,name)?real[name]:stub();
const context=vm.createContext(sandbox);
vm.runInContext("globalThis.window=globalThis;globalThis.self=globalThis;",context);
vm.runInContext(input.i18n,context,{filename:"i18n.js"});
vm.runInContext(input.bundle,context,{filename:"app.js"});
context.__probeInput=input;
const out=vm.runInContext(String.raw`(()=>{
 const p=globalThis.__pinProbe;if(!p)throw new Error("the bundle did not reach its last statement");
 const text=Function.prototype.toString;
 const canon=(v,depth=0,seen=new Set())=>{
  if(v===null)return null;const t=typeof v;
  if(t==="undefined")return {"$":"undefined"};if(t==="number"&&!Number.isFinite(v))return {"$number":String(v)};
  if(t==="number"||t==="string"||t==="boolean")return v;if(t==="bigint"||t==="symbol")return {["$"+t]:String(v)};
  if(t==="function")return {"$function":text.call(v)};
  if(seen.has(v))return {"$":"cycle"};if(depth>6)return {"$":"deep"};seen.add(v);let out;
  if(Array.isArray(v))out={"$array":v.map(x=>canon(x,depth+1,seen)),"$frozen":Object.isFrozen(v)};
  else if(v instanceof Set)out={"$set":[...v].map(x=>JSON.stringify(canon(x,depth+1,seen))).sort()};
  else if(v instanceof Map)out={"$map":[...v].map(([k,x])=>JSON.stringify([canon(k,depth+1,seen),canon(x,depth+1,seen)])).sort()};
  else if(v instanceof WeakMap||v instanceof WeakSet)out={"$":Object.prototype.toString.call(v)};
  else{const props={};for(const k of Object.getOwnPropertyNames(v).sort()){const d=Object.getOwnPropertyDescriptor(v,k);
    props[k]="value" in d?canon(d.value,depth+1,seen):{"$get":d.get?text.call(d.get):null,"$set":d.set?text.call(d.set):null};}
   const proto=Object.getPrototypeOf(v);out={"$class":proto&&proto.constructor?proto.constructor.name:null,"$frozen":Object.isFrozen(v),props};}
  seen.delete(v);return out;};
 const input=globalThis.__probeInput,result={functions:{},values:{},behaviour:{}};
 for(const item of input.functions){let holder=p,key=item.path[0],value;
  if(item.path.length===2){holder=p[item.path[0]];key=item.path[1];}
  const d=holder&&Object.getOwnPropertyDescriptor(holder,key);
  if(!d)value={"missing":true};else if(!("value" in d)&&holder!==p)value={"accessor":true};
  else{const v=holder!==p?d.value:p[key];value=typeof v==="function"?{"text":text.call(v)}:{"not_a_function":typeof v};}
  result.functions[item.id]=value;}
 for(const name of input.values)result.values[name]=JSON.stringify(canon(p[name]));
 const b=result.behaviour;
 const good={current_quality:{accepted:true,reasons:[]},current_fix:{qual:4,fix_seq:5,stale:false,utc:"120000.00"}};
 const stale={current_quality:{accepted:true,reasons:[]},current_fix:{qual:4,fix_seq:6,stale:true,utc:"120001.00"}};
 const noFix={current_quality:{accepted:false,reasons:["no_position"]},current_fix:{qual:0,fix_seq:7,stale:false,utc:"120002.00"}};
 b.approvedGood=p.measurementApproved(good);b.approvedStale=p.measurementApproved(stale);b.approvedNoFix=p.measurementApproved(noFix);
 b.usableStale=p.fixIsUsable(stale.current_fix);
 p.ingestFreshness({current_fix:{fix_seq:8,stale:true}});
 b.latchHoldsSameSeq=p.fixIsUsable({fix_seq:8,stale:false});b.latchReleasesNewerSeq=p.fixIsUsable({fix_seq:9,stale:false});
 const previous=(age,utc)=>({qual:4,fix_seq:10,stale:false,utc:"120005.00",receiver_accuracy:null,
  previous_receiver_accuracy:{utc:utc||"120004.00",age_ms:age,horizontal_sigma_m:.021,altitude_sigma_m:.034}});
 b.previousYoung=Boolean(p.previousAccuracy(previous(900),0));b.previousAtLimit=Boolean(p.previousAccuracy(previous(900),1100));
 b.previousSameEpoch=Boolean(p.previousAccuracy(previous(100,"120005.00"),0));
 b.displayCurrent=p.displayAccuracy({qual:4,fix_seq:10,utc:"120005.00",receiver_accuracy:{utc:"120005.00",horizontal_sigma_m:.01}}).horizontal_sigma_m;
 b.displayPrevious=p.displayAccuracy(previous(900)).horizontal_sigma_m;b.displayOld=JSON.stringify(p.displayAccuracy(previous(2500)));
 const r=p.FEEDBACK_RANK;b.rank=r.critical>r.warn&&r.warn>r.running&&r.running>r.ok&&r.ok===r.info;
 return JSON.stringify(result);})()`,context);
process.stdout.write(out);
"""
BEHAVIOUR = dict(approvedGood=True, approvedStale=False, approvedNoFix=False, usableStale=False,
                 latchHoldsSameSeq=False, latchReleasesNewerSeq=True, previousYoung=True, previousAtLimit=False,
                 previousSameEpoch=False, displayCurrent=0.01, displayPrevious=0.021, displayOld="{}", rank=True)


def without_comment_lines(text):
    return "\n".join(line for line in text.split("\n") if not line.strip().startswith("//"))


def digest_of(text):
    """The pin digest of a construct text (multi-line constructs include their final line break)."""
    return hashlib.sha256((text + "\n" if "\n" in text else text).encode("utf-8")).hexdigest()


def fixtures(root=ROOT):
    return {name: json.loads((Path(root) / "tests/fixtures" / name).read_text(encoding="utf-8")) for name in FIXTURES}


_FUNCTION = re.compile(r"^(?:async\s+)?function\s*\*?\s*([A-Za-z_$][\w$]*)\s*\($")
_CLASS = re.compile(r"^class\s+([A-Za-z_$][\w$]*)\s*$")
_METHOD = re.compile(r"^(?:async\s+)?([A-Za-z_$][\w$]*)\($")
_OWNER = re.compile(r"^(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=$")


def oracle_path(key):
    """(runtime path, optional) the oracle reads for a pin key, parsed from the key text alone.

    The oracle never depends on the static lexer: a function, class or exported member is found by
    the names its key spells. Pins without a runtime value (statements, local helpers) give None."""
    segments = key.split("|")[1:]
    last = segments[-1]
    named = _FUNCTION.match(last) or _CLASS.match(last)
    if len(segments) == 1:
        return ([named.group(1)], False) if named else None
    owner = _OWNER.match(segments[0])
    if not owner:
        return None
    if len(segments) == 2 and named:
        return [owner.group(1), named.group(1)], True  # kit helpers are reached through the exported member map
    method = _METHOD.match(last)
    if len(segments) == 3 and segments[1] == "return {" and method:
        return [owner.group(1), method.group(1)], False
    return None


def run_probe(root=ROOT):
    """Raw probe result for the assembled bundle under root (items from the fixtures under root)."""
    data = fixtures(root)
    functions = {key: path for fixture in data.values() for key in fixture["pins"] if (path := oracle_path(key))}
    values = sorted({name for fixture in data.values() for name in fixture.get("runtime_values", {})})
    exports = {path[0] for path, _ in functions.values()} | set(values) | {
        "measurementApproved", "fixIsUsable", "ingestFreshness", "previousAccuracy", "displayAccuracy", "FEEDBACK_RANK"}
    bundle = push.render_app_js(str(root), strip_indent=False).decode("utf-8")  # before the indent strip
    footer = push.APP_JS_FOOTER.decode("utf-8")
    if not bundle.endswith(footer):
        raise AssertionError("bundle footer changed")
    export = "globalThis.__pinProbe={" + ",".join("get %s(){return %s;}" % (name, name) for name in sorted(exports)) + "};\n"
    payload = {"globals": list(BROWSER_GLOBALS), "bundle": bundle[:-len(footer)] + export + footer,
               "i18n": push.render_i18n_js(str(root)).decode("utf-8"),
               "functions": [{"id": key, "path": path} for key, (path, _) in sorted(functions.items())],
               "values": values}
    if not NODE:
        raise AssertionError("Node is required for the bundle probe (set ESP_RTK_ALLOW_NO_NODE=1 to skip it)")
    run = subprocess.run([NODE, "-e", PROBE], input=json.dumps(payload), capture_output=True, text=True, timeout=120)
    if run.returncode:
        raise AssertionError(run.stderr[-3000:])
    result = json.loads(run.stdout)
    result["optional_functions"] = sorted(key for key, (_, optional) in functions.items() if optional)
    result["root"] = str(root)
    return result


def oracle_problems(result, fixture_data):
    """Running functions whose text differs from their pin, and values whose digest differs from runtime_values.

    A function matches when the digest of its runtime text equals the pin digest, or when its pinned
    source still has the pin digest and its runtime text is that source without whole comment lines
    (the build drops them) plus exactly the translator-fallback edits that a real parser permits
    (Z1d, tests/fallback_parser.js). That comparison never uses the build's own transform."""
    problems, pending = [], []
    for key, actual in sorted(result["functions"].items()):
        if key not in fixture_data["pins"]:
            continue
        if actual.get("missing") and key in result["optional_functions"]:
            continue  # an unexported kit helper: its static pin and scope checks remain
        if "text" not in actual:
            problems.append("%s: runtime value is %s" % (key, actual))
            continue
        if digest_of(actual["text"]) == fixture_data["pins"][key]:
            continue
        try:
            source = pin_source(key, result["root"]).rstrip("\n")
        except (PinError, OSError) as error:
            problems.append("%s: running function differs from its pin and the source cannot be read: %s" % (key, error))
            continue
        if digest_of(source) != fixture_data["pins"][key]:
            problems.append("%s: the running function differs from its pinned source" % key)
            continue
        pending.append((key, without_comment_lines(source), actual["text"]))
    if pending:
        import fallback_parser
        verdicts = fallback_parser.check_constructs(result["root"], pending)
        problems += ["%s: the running function differs from its pinned source (%s)" % (key, verdicts[key].get("reason"))
                     for key, _source, _actual in pending if not verdicts[key]["ok"]]
    for name, digest in sorted(fixture_data.get("runtime_values", {}).items()):
        value = result["values"].get(name)
        if value is None or hashlib.sha256(value.encode("utf-8")).hexdigest() != digest:
            problems.append("runtime value of %s differs from its pinned snapshot: %s" % (name, (value or "missing")[:300]))
    return problems


def node_allowed_missing():
    return os.environ.get("ESP_RTK_ALLOW_NO_NODE") == "1"
