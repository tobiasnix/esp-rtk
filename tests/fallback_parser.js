// SPDX-License-Identifier: AGPL-3.0-only
// Z1d parser proof (R-112): the shipped app.js equals the UNTRANSFORMED reference render with exactly the
// permitted translator-fallback edits, derived from a real JavaScript parser (Acorn), never from the
// build's own scanner. Requires the Debian package node-acorn (require("acorn")); without it this
// script fails, and so does tests/test_fallback_parser.py.
//
// Input (stdin, JSON):
//   {"mode":"bundle","reference":<path>,"shipped":<path>,"i18n":<path>}
//   {"mode":"constructs","i18n":<path>,"items":[{"id":..,"reference":<text>,"shipped":<text>},..]}
// Files are read as bytes; there is no newline normalisation. Output (stdout, JSON), see below.
//
// The permitted edit (one rule, the same as push.translation_fallback_edits):
//   a CallExpression whose callee is the Identifier tr or trText (in bundle mode: the program's only
//   binding of that name - a const at the top of the bundle's IIFE, every other occurrence a callee),
//   with 2 or 3 arguments and no spread, where
//   - argument 1 is a string Literal written in double quotes without a backslash whose value is a
//     dictionary key with a non-empty EN text different from the key and a DE entry,
//   - argument 2 is a string Literal whose DECODED value is not empty,
//   - neither literal contains a line terminator (\n \r U+2028 U+2029) in its source text,
//   - the boundary rule (below);
//   edit: 2 arguments -> delete source[arg1.end, arg2.end); 3 arguments -> arg2 becomes "null".
//
//   Boundary rule (worded identically in push.translation_fallback_edits): the text is exactly
//   NAME("KEY","FALLBACK") for two arguments, or NAME("KEY","FALLBACK", followed directly by
//   the third argument for three - no blank, comment or line break anywhere in it - and the
//   third argument does not begin with "(" (a parenthesised expression or arrow parameters).
"use strict";
const fs = require("fs");
const acorn = require("acorn");

const TRANSLATORS = new Set(["tr", "trText"]);
const LINE_TERMINATOR = /[\n\r\u2028\u2029]/;
const PARSE = {ecmaVersion: "latest", sourceType: "script", allowHashBang: false};

function children(node) {
  const out = [];
  for (const [key, value] of Object.entries(node)) {
    if (key === "type" || key === "start" || key === "end") continue;
    if (Array.isArray(value)) value.forEach((item, index) => { if (item && typeof item.type === "string") out.push([item, key, index]); });
    else if (value && typeof value.type === "string") out.push([value, key, null]);
  }
  return out;
}

function walk(root, visit) {
  const stack = [[root, null, null]];
  while (stack.length) {
    const [node, parent, key] = stack.pop();
    visit(node, parent, key);
    for (const [child, childKey] of children(node)) stack.push([child, node, childKey]);
  }
}

function bundleTop(program) {
  const statement = program.body.length === 1 && program.body[0];
  const call = statement && statement.type === "ExpressionStatement" && statement.expression;
  const arrow = call && call.type === "CallExpression" && call.callee;
  return arrow && arrow.type === "ArrowFunctionExpression" && arrow.body.type === "BlockStatement" ? arrow.body : null;
}

function bindingProblems(program) {
  const top = bundleTop(program), problems = [], declared = {tr: 0, trText: 0};
  if (!top) return ["the bundle is not one arrow IIFE"];
  const topDeclarations = new Set(top.body.filter(node => node.type === "VariableDeclaration" && node.kind === "const"));
  const declaratorOwner = new Map();
  walk(program, (node, parent) => { if (node.type === "VariableDeclarator") declaratorOwner.set(node, parent); });
  walk(program, (node, parent, key) => {
    if (node.type !== "Identifier" || !TRANSLATORS.has(node.name)) return;
    if (parent && !parent.computed && ((parent.type === "MemberExpression" && key === "property") ||
        ((parent.type === "Property" || parent.type === "MethodDefinition" || parent.type === "PropertyDefinition") &&
         key === "key" && !(parent.type === "Property" && parent.shorthand)))) return;
    if (parent && parent.type === "CallExpression" && key === "callee") return;
    if (parent && parent.type === "VariableDeclarator" && key === "id" && topDeclarations.has(declaratorOwner.get(parent))) {
      declared[node.name] += 1;
      return;
    }
    problems.push(node.name + " at " + node.start + " is used other than as a plain call (" + (parent ? parent.type + "." + key : "root") + ")");
  });
  for (const [name, count] of Object.entries(declared)) if (count !== 1) problems.push(name + " is declared " + count + " times at the top level");
  return problems;
}

function keyKnown(dictionaries, key) {
  const en = Object.prototype.hasOwnProperty.call(dictionaries.en, key) ? dictionaries.en[key] : undefined;
  return typeof en === "string" && en !== "" && en !== key && Object.prototype.hasOwnProperty.call(dictionaries.de, key);
}

function permittedEdits(program, source, dictionaries, offset) {
  const edits = [];
  walk(program, node => {
    if (node.type !== "CallExpression" || node.callee.type !== "Identifier" || !TRANSLATORS.has(node.callee.name)) return;
    const args = node.arguments;
    if ((args.length !== 2 && args.length !== 3) || args.some(arg => arg.type === "SpreadElement")) return;
    const [key, fallback] = args;
    if (key.type !== "Literal" || typeof key.value !== "string" || fallback.type !== "Literal" || typeof fallback.value !== "string") return;
    const keyRaw = source.slice(key.start, key.end), fallbackRaw = source.slice(fallback.start, fallback.end);
    if (!keyRaw.startsWith('"') || keyRaw.includes("\\") || !keyKnown(dictionaries, key.value)) return;
    if (fallback.value === "" || LINE_TERMINATOR.test(keyRaw) || LINE_TERMINATOR.test(fallbackRaw)) return;
    if (source.slice(node.callee.end, key.start) !== "(" || source.slice(key.end, fallback.start) !== ",") return;
    // Boundary rule. A parenthesised third argument starts behind its "(" in the tree, so the slice is not ",";
    // arrow parameters start at "(" itself and are excluded by the first character.
    if (args.length === 2 ? source.slice(fallback.end, node.end) !== ")"
      : source.slice(fallback.end, args[2].start) !== "," || source[args[2].start] === "(") return;
    edits.push(args.length === 2 ? {start: key.end - offset, end: fallback.end - offset, text: "", key: key.value}
      : {start: fallback.start - offset, end: fallback.end - offset, text: "null", key: key.value});
  });
  return edits.sort((a, b) => a.start - b.start);
}

function applyEdits(text, edits) {
  let out = "", last = 0, shift = 0;
  const placeholders = new Map();
  for (const edit of edits) {
    if (edit.start < last) throw new Error("overlapping edits at " + edit.start);
    out += text.slice(last, edit.start) + edit.text;
    if (edit.text === "null") placeholders.set(edit.start + shift, edit.key);
    shift += edit.text.length - (edit.end - edit.start);
    last = edit.end;
  }
  return {text: out + text.slice(last), placeholders};
}

function firstDifference(a, b) {
  const length = Math.min(a.length, b.length);
  for (let i = 0; i < length; i++) if (a[i] !== b[i]) return i;
  return a.length === b.length ? -1 : length;
}

// Every remaining translator call with a second argument in the SHIPPED bundle, as a multiset per class.
function retained(program, source, placeholders) {
  const classes = {placeholder: [], empty: [], template: [], dynamic_key: [], unvalidated_null: [], other: []};
  walk(program, node => {
    if (node.type !== "CallExpression" || node.callee.type !== "Identifier" || !TRANSLATORS.has(node.callee.name)) return;
    if (node.arguments.length < 2) return;
    const [key, fallback] = node.arguments, text = source.slice(node.start, fallback.end);
    if (fallback.type === "Literal" && fallback.value === null) {
      if (placeholders.get(fallback.start) === key.value) classes.placeholder.push(key.value);
      else classes.unvalidated_null.push(text);
    } else if (!(key.type === "Literal" && typeof key.value === "string")) classes.dynamic_key.push(text);
    else if (fallback.type === "TemplateLiteral") classes.template.push(text);
    else if (fallback.type === "Literal" && fallback.value === "") classes.empty.push(text);
    else classes.other.push(text);
  });
  for (const list of Object.values(classes)) list.sort();
  return classes;
}

function bundle(input, dictionaries) {
  const referenceBytes = fs.readFileSync(input.reference), shippedBytes = fs.readFileSync(input.shipped);
  const reference = referenceBytes.toString("utf8"), shipped = shippedBytes.toString("utf8");
  const result = {ok: false, binding: [], edits: {deleted: 0, placeholder: 0}, mismatch: null, classes: null};
  if (!Buffer.from(reference, "utf8").equals(referenceBytes)) throw new Error("reference is not valid UTF-8");
  const program = acorn.parse(reference, PARSE);
  result.binding = bindingProblems(program);
  const edits = result.binding.length ? [] : permittedEdits(program, reference, dictionaries, 0);
  for (const edit of edits) result.edits[edit.text ? "placeholder" : "deleted"] += 1;
  const expected = applyEdits(reference, edits), expectedBytes = Buffer.from(expected.text, "utf8");
  const at = firstDifference(expectedBytes, shippedBytes);
  if (at >= 0) result.mismatch = {byte: at, expected: expectedBytes.subarray(Math.max(0, at - 80), at + 80).toString("utf8"),
    shipped: shippedBytes.subarray(Math.max(0, at - 80), at + 80).toString("utf8")};
  let shippedProgram = null;
  try { shippedProgram = acorn.parse(shipped, PARSE); } catch (error) { result.shipped_parse_error = String(error); }
  if (shippedProgram) result.classes = retained(shippedProgram, shipped, at < 0 ? expected.placeholders : new Map());
  result.ok = !result.binding.length && at < 0 && !!shippedProgram;
  return result;
}

function parseConstruct(text) {
  for (const [prefix, suffix] of [["(", ")"], ["({", "})"], ["(class{", "})"], ["", ""]]) {
    try { return {program: acorn.parse(prefix + text + suffix, PARSE), offset: prefix.length, source: prefix + text + suffix}; } catch (_) { /* next wrapping */ }
  }
  return null;
}

function constructs(input, dictionaries) {
  const results = {};
  for (const item of input.items) {
    const parsed = parseConstruct(item.reference);
    if (!parsed) { results[item.id] = {ok: false, reason: "reference does not parse"}; continue; }
    const edits = permittedEdits(parsed.program, parsed.source, dictionaries, parsed.offset);
    const expected = applyEdits(item.reference, edits).text;
    const at = firstDifference(expected, item.shipped);
    results[item.id] = at < 0 ? {ok: true, edits: edits.length}
      : {ok: false, reason: "differs at " + at, expected: expected.slice(Math.max(0, at - 60), at + 60), shipped: item.shipped.slice(Math.max(0, at - 60), at + 60)};
  }
  return results;
}

const input = JSON.parse(fs.readFileSync(0, "utf8"));
const dictionaries = require(require("path").resolve(input.i18n)).dictionaries;
process.stdout.write(JSON.stringify(input.mode === "bundle" ? bundle(input, dictionaries) : constructs(input, dictionaries)));
