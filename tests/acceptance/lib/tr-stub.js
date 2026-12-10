// SPDX-License-Identifier: AGPL-3.0-only
// Z1d: the shipped app.js carries no English fallbacks (tr("key") / tr("key",null,values)), so code cut out of it
// needs the dictionary. trStub() returns JavaScript that defines tr (and trText unless text is false) like the app:
// tr gives the dictionary text with {name} values HTML-escaped as RtkI18n.t does, a key without text gives the
// fallback unfilled and a missing fallback the key; trText fills the raw values. tests/ui_fixtures.tr_stub uses it.
"use strict";
const path = require("path");

function trStub(root = process.cwd(), {language = "en", text = true} = {}) {
  const dictionaries = require(path.resolve(root, "i18n.js")).dictionaries;
  const texts = Object.assign({}, dictionaries.en, dictionaries[language]);
  return "const TR_STUB_TEXTS=" + JSON.stringify(texts) + ";\n" +
    "const tr=(key,fallback,values)=>{const own=Object.prototype.hasOwnProperty.call(TR_STUB_TEXTS,key)&&TR_STUB_TEXTS[key];" +
    "if(!own)return fallback??key;let text=own;for(const name of Object.keys(values||{}))text=text.split(\"{\"+name+\"}\")" +
    ".join(String(values[name]).replace(/[&<>\"']/g,c=>({\"&\":\"&amp;\",\"<\":\"&lt;\",\">\":\"&gt;\",'\"':\"&quot;\",\"'\":\"&#39;\"})[c]));" +
    "return text;};\n" +
    (text ? "const trText=(key,fallback,values)=>tr(key,fallback).replace(/\\{(\\w+)\\}/g,(match,name)=>" +
      "values&&Object.prototype.hasOwnProperty.call(values,name)?String(values[name]):match);\n" : "");
}

module.exports = {trStub};
