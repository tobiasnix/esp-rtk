// SPDX-License-Identifier: AGPL-3.0-only
// Independent proof of the app.js indent strip (tests/test_indent_strip.py): Acorn parses the bundle
// before and after the strip and the token streams must be identical - token type, cooked value
// (strings, template elements, numbers, names), regex pattern and flags and the exact source text of
// every token - and so must every comment (type and text) and the number of lines. Shares no code with
// push.py. Requires the Debian package node-acorn (require("acorn")); without it this script fails.
// Input on stdin: {"pairs": [{"id": ..., "reference": path, "stripped": path}]}; output: one result per id.
"use strict";
const fs = require("fs");
const acorn = require("acorn");

const PARSE = {ecmaVersion: "latest", sourceType: "script", allowHashBang: false};
const LINE_BREAK = /\r\n|[\n\r\u2028\u2029]/g;

function valueOf(token) {
  const value = token.value;
  if (value && typeof value === "object" && "pattern" in value) return ["regex", value.pattern, value.flags];
  if (typeof value === "bigint") return ["bigint", String(value)];
  if (value === undefined) return ["none"];
  return [typeof value, value];
}

function stream(text) {
  const tokens = [], comments = [];
  acorn.parse(text, {...PARSE, onToken: tokens, onComment: comments});
  return {
    tokens: tokens.map(token => [token.type.label, valueOf(token), text.slice(token.start, token.end)]),
    comments: comments.map(comment => [comment.type, comment.value]),
    lines: (text.match(LINE_BREAK) || []).length + 1,
  };
}

function firstDifference(left, right) {
  const size = Math.max(left.length, right.length);
  for (let index = 0; index < size; index += 1) {
    if (JSON.stringify(left[index]) !== JSON.stringify(right[index])) {
      return {index, reference: left[index] === undefined ? null : left[index],
        stripped: right[index] === undefined ? null : right[index]};
    }
  }
  return null;
}

function compare(pair) {
  const result = {id: pair.id, ok: false, parse_error: null, lines: null, tokens: 0, comments: 0,
    token_mismatch: null, comment_mismatch: null};
  let reference, stripped;
  try {
    reference = stream(fs.readFileSync(pair.reference, "utf8"));
    stripped = stream(fs.readFileSync(pair.stripped, "utf8"));
  } catch (error) {
    result.parse_error = String(error);
    return result;
  }
  result.lines = [reference.lines, stripped.lines];
  result.tokens = reference.tokens.length;
  result.comments = reference.comments.length;
  result.token_mismatch = firstDifference(reference.tokens, stripped.tokens);
  result.comment_mismatch = firstDifference(reference.comments, stripped.comments);
  result.ok = !result.token_mismatch && !result.comment_mismatch && reference.lines === stripped.lines;
  return result;
}

const input = JSON.parse(fs.readFileSync(0, "utf8"));
process.stdout.write(JSON.stringify(input.pairs.map(compare)));
