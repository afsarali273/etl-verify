/* A small YAML reader and writer for etl-verify files.
   It reads what PyYAML's safe loader reads for these files (block and flow collections,
   quoted and block scalars, YAML 1.1 booleans and numbers, no dates), refuses anchors and tags,
   and writes YAML that PyYAML reads back to the same value. */
(function (root) {
  "use strict";

  class YamlError extends Error {
    constructor(message, line) {
      super(line ? `Line ${line}: ${message}` : message);
      this.line = line;
    }
  }

  const BOOL_TRUE = /^(?:y|Y|yes|Yes|YES|true|True|TRUE|on|On|ON)$/;
  const BOOL_FALSE = /^(?:n|N|no|No|NO|false|False|FALSE|off|Off|OFF)$/;
  const NULL = /^(?:~|null|Null|NULL|)$/;
  const INT = /^[-+]?(?:0b[01_]+|0x[0-9a-fA-F_]+|0[0-7_]+|0|[1-9][0-9_]*|[1-9][0-9_]*(?::[0-5]?[0-9])+)$/;
  const FLOAT = /^(?:[-+]?(?:[0-9][0-9_]*)\.[0-9_]*(?:[eE][-+][0-9]+)?|\.[0-9_]+(?:[eE][-+][0-9]+)?|[-+]?[0-9][0-9_]*(?::[0-5]?[0-9])+\.[0-9_]*|[-+]?\.(?:inf|Inf|INF)|\.(?:nan|NaN|NAN))$/;
  // PyYAML treats a bare y or n as a string, unlike the YAML 1.1 specification.
  const PY_BOOL_TRUE = /^(?:yes|Yes|YES|true|True|TRUE|on|On|ON)$/;
  const PY_BOOL_FALSE = /^(?:no|No|NO|false|False|FALSE|off|Off|OFF)$/;

  function resolve(text) {
    if (NULL.test(text)) return null;
    if (PY_BOOL_TRUE.test(text)) return true;
    if (PY_BOOL_FALSE.test(text)) return false;
    if (INT.test(text)) return parseInteger(text);
    if (FLOAT.test(text)) return parseFloat_(text);
    return text;
  }

  function parseInteger(text) {
    let sign = 1, t = text.replace(/_/g, "");
    if (t[0] === "-" || t[0] === "+") { if (t[0] === "-") sign = -1; t = t.slice(1); }
    if (t.includes(":")) return sign * t.split(":").reduce((a, p) => a * 60 + Number(p), 0);
    if (t.startsWith("0b")) return sign * parseInt(t.slice(2), 2);
    if (t.startsWith("0x")) return sign * parseInt(t.slice(2), 16);
    if (t.length > 1 && t[0] === "0") return sign * parseInt(t, 8);
    return sign * Number(t);
  }

  function parseFloat_(text) {
    let t = text.replace(/_/g, "").toLowerCase();
    if (t.endsWith(".nan")) return NaN;
    let sign = 1;
    if (t[0] === "-" || t[0] === "+") { if (t[0] === "-") sign = -1; t = t.slice(1); }
    if (t === ".inf") return sign * Infinity;
    if (t.includes(":")) return sign * t.split(":").reduce((a, p) => a * 60 + Number(p), 0);
    return sign * Number(t);
  }

  /* ---------- Reading ---------- */

  function parse(source) {
    const raw = String(source).replace(/^﻿/, "").replace(/\r\n?/g, "\n").split("\n");
    const lines = [];
    raw.forEach((text, i) => {
      if (/^\t/.test(text) || /^ *\t/.test(text)) throw new YamlError("tabs are not allowed for indentation", i + 1);
      lines.push({ text, no: i + 1 });
    });
    const state = { lines, pos: 0, anchors: {} };
    skipBlank(state);
    if (state.pos < lines.length && /^---\s*(#.*)?$/.test(lines[state.pos].text)) { state.pos++; skipBlank(state); }
    if (state.pos >= lines.length) return null;
    const first = current(state);
    const value = parseNode(state, first.indent);
    skipBlank(state);
    if (state.pos < lines.length) {
      const rest = lines[state.pos];
      if (!/^\.\.\.\s*$/.test(rest.text)) throw new YamlError("unexpected content; check the indentation", rest.no);
    }
    return value;
  }

  const clone = v => (v === null || typeof v !== "object" ? v : JSON.parse(JSON.stringify(v)));

  function alias(state, name, no) {
    if (!Object.prototype.hasOwnProperty.call(state.anchors, name)) throw new YamlError(`unknown alias *${name}`, no);
    return clone(state.anchors[name]);
  }

  // Split "&name rest" into the anchor name and the rest.
  function anchorOf(text) {
    const m = /^&([^\s\[\]{},]+)\s*(.*)$/.exec(text);
    return m ? [m[1], m[2]] : [null, text];
  }

  function isBlank(text) { return /^\s*(#.*)?$/.test(text); }
  function skipBlank(state) { while (state.pos < state.lines.length && isBlank(state.lines[state.pos].text)) state.pos++; }
  function indentOf(text) { return text.length - text.replace(/^ +/, "").length; }

  function current(state) {
    const line = state.lines[state.pos];
    const indent = line.indent !== undefined ? line.indent : indentOf(line.text);
    const body = line.body !== undefined ? line.body : line.text.slice(indent);
    return { indent, body, no: line.no, line };
  }

  // Remove a trailing comment that is outside quotes.
  function stripComment(text) {
    let quote = null;
    for (let i = 0; i < text.length; i++) {
      const c = text[i];
      if (quote) {
        if (quote === '"' && c === "\\") { i++; continue; }
        if (c === quote) {
          if (quote === "'" && text[i + 1] === "'") { i++; continue; }
          quote = null;
        }
      } else if ((c === '"' || c === "'") && (i === 0 || /[\s\[{,:]/.test(text[i - 1]))) {
        quote = c;
      } else if (c === "#" && (i === 0 || /\s/.test(text[i - 1]))) {
        return text.slice(0, i).replace(/\s+$/, "");
      }
    }
    return text.replace(/\s+$/, "");
  }

  function parseNode(state, indent) {
    skipBlank(state);
    if (state.pos >= state.lines.length) return null;
    const cur = current(state);
    if (cur.indent < indent) return null;
    const body = stripComment(cur.body);
    if (/^-(\s|$)/.test(body)) return parseSequence(state, cur.indent);
    if (findMappingColon(body) >= 0) return parseMapping(state, cur.indent);
    // A lone scalar or flow collection.
    return parseInlineValue(state, body, cur, cur.indent - 1);
  }

  // Position of the ':' that ends a mapping key on this line, or -1.
  function findMappingColon(body) {
    if (/^[\[{]/.test(body)) {
      // A flow collection used as a key is not supported; treat as a value.
      return -1;
    }
    let i = 0;
    if (body[0] === '"' || body[0] === "'") {
      const end = endOfQuoted(body, 0);
      if (end < 0) return -1;
      i = end + 1;
      while (body[i] === " ") i++;
      return body[i] === ":" && (i + 1 === body.length || body[i + 1] === " ") ? i : -1;
    }
    for (; i < body.length; i++) {
      if (body[i] === ":" && (i + 1 === body.length || body[i + 1] === " ")) return i;
      if (body[i] === "#" && i > 0 && body[i - 1] === " ") return -1;
    }
    return -1;
  }

  function endOfQuoted(text, start) {
    const q = text[start];
    for (let i = start + 1; i < text.length; i++) {
      if (q === '"' && text[i] === "\\") { i++; continue; }
      if (text[i] === q) {
        if (q === "'" && text[i + 1] === "'") { i++; continue; }
        return i;
      }
    }
    return -1;
  }

  function parseKey(text, no) {
    text = text.trim();
    if (text[0] === '"' || text[0] === "'") return unquote(text, no);
    if (/^[&*!|>%@`]/.test(text)) throw new YamlError(`unsupported key ${text}`, no);
    const value = resolve(text);
    return value === null ? "null" : String(value);
  }

  function parseMapping(state, indent) {
    const result = {};
    while (true) {
      skipBlank(state);
      if (state.pos >= state.lines.length) break;
      const cur = current(state);
      if (cur.indent < indent) break;
      if (cur.indent > indent) throw new YamlError("unexpected indentation", cur.no);
      const body = stripComment(cur.body);
      if (/^-(\s|$)/.test(body)) break;
      const colon = findMappingColon(body);
      if (colon < 0) throw new YamlError("expected 'name: value'", cur.no);
      const key = parseKey(body.slice(0, colon), cur.no);
      if (Object.prototype.hasOwnProperty.call(result, key)) throw new YamlError(`duplicate key '${key}'`, cur.no);
      const [anchor, rest] = anchorOf(body.slice(colon + 1).trim());
      if (anchor) {
        if (rest === "") {
          state.pos++;
          skipBlank(state);
          const next = state.pos < state.lines.length ? current(state) : null;
          result[key] = next && (next.indent > indent || (next.indent === indent && /^-(\s|$)/.test(stripComment(next.body))))
            ? parseNode(state, next.indent) : null;
        } else {
          result[key] = parseInlineValue(state, rest, cur, indent);
        }
        state.anchors[anchor] = clone(result[key]);
        continue;
      }
      if (rest === "") {
        state.pos++;
        skipBlank(state);
        if (state.pos < state.lines.length) {
          const next = current(state);
          const nextBody = stripComment(next.body);
          if (next.indent > indent || (next.indent === indent && /^-(\s|$)/.test(nextBody))) {
            result[key] = parseNode(state, next.indent);
            continue;
          }
        }
        result[key] = null;
      } else {
        result[key] = parseInlineValue(state, rest, cur, indent);
      }
    }
    return result;
  }

  function parseSequence(state, indent) {
    const result = [];
    while (true) {
      skipBlank(state);
      if (state.pos >= state.lines.length) break;
      const cur = current(state);
      if (cur.indent !== indent) {
        if (cur.indent > indent) throw new YamlError("unexpected indentation", cur.no);
        break;
      }
      const body = stripComment(cur.body);
      if (!/^-(\s|$)/.test(body)) break;
      const after = cur.body.slice(1);
      const content = after.replace(/^ +/, "");
      if (stripComment(content) === "") {
        state.pos++;
        skipBlank(state);
        if (state.pos < state.lines.length && current(state).indent > indent) result.push(parseNode(state, current(state).indent));
        else result.push(null);
        continue;
      }
      const [anchor, itemText] = anchorOf(stripComment(content));
      if (anchor && itemText === "") {
        state.pos++;
        skipBlank(state);
        const value = state.pos < state.lines.length && current(state).indent > indent ? parseNode(state, current(state).indent) : null;
        state.anchors[anchor] = clone(value);
        result.push(value);
        continue;
      }
      if (anchor || itemText[0] === "*") {
        const value = parseInlineValue(state, itemText, cur, indent);
        if (anchor) state.anchors[anchor] = clone(value);
        result.push(value);
        continue;
      }
      // Re-read the rest of this line as a node indented to where its content starts.
      const column = indent + 1 + (after.length - content.length);
      cur.line.indent = column;
      cur.line.body = content;
      result.push(parseNode(state, column));
    }
    return result;
  }

  function parseInlineValue(state, rest, cur, parentIndent) {
    if (rest[0] === "*") {
      const m = /^\*([^\s\[\]{},]+)\s*$/.exec(rest);
      if (!m) throw new YamlError("an alias stands alone, such as *name", cur.no);
      state.pos++;
      return alias(state, m[1], cur.no);
    }
    if (/^[&!]/.test(rest)) throw new YamlError("tags and nested anchors are not supported", cur.no);
    if (/^[|>]/.test(rest)) return parseBlockScalar(state, rest, cur, parentIndent);
    if (rest[0] === "[" || rest[0] === "{") {
      let text = rest;
      state.pos++;
      while (!flowComplete(text)) {
        if (state.pos >= state.lines.length) throw new YamlError("unclosed [ or {", cur.no);
        text += " " + stripComment(state.lines[state.pos].text.trim());
        state.pos++;
      }
      const reader = new FlowReader(text, cur.no, state);
      const value = reader.value();
      reader.space();
      if (reader.i < text.length) throw new YamlError("unexpected text after ] or }", cur.no);
      return value;
    }
    if (rest[0] === '"' || rest[0] === "'") {
      let text = rest;
      state.pos++;
      while (endOfQuoted(text, 0) < 0) {
        if (state.pos >= state.lines.length) throw new YamlError("unclosed quote", cur.no);
        const next = state.lines[state.pos].text.trim();
        text += next === "" ? "\n" : (text.endsWith("\n") ? "" : " ") + next;
        state.pos++;
      }
      const end = endOfQuoted(text, 0);
      if (stripComment(text.slice(end + 1)).trim() !== "") throw new YamlError("unexpected text after the closing quote", cur.no);
      return unquote(text.slice(0, end + 1), cur.no);
    }
    // Plain scalar, possibly continued on more-indented lines.
    let text = rest;
    state.pos++;
    while (state.pos < state.lines.length) {
      const line = state.lines[state.pos];
      if (isBlank(line.text)) {
        let look = state.pos;
        while (look < state.lines.length && isBlank(state.lines[look].text)) look++;
        if (look < state.lines.length && indentOf(state.lines[look].text) > parentIndent && line.text.trim() === "" &&
            !continuesStructure(state.lines[look].text, parentIndent)) {
          text += "\n"; state.pos++; continue;
        }
        break;
      }
      const ind = indentOf(line.text);
      if (ind <= parentIndent || continuesStructure(line.text, parentIndent)) break;
      const piece = stripComment(line.text.trim());
      text += (text.endsWith("\n") ? "" : " ") + piece;
      state.pos++;
    }
    return resolve(text.trim());
  }

  function continuesStructure(text, parentIndent) {
    const ind = indentOf(text);
    const body = stripComment(text.slice(ind));
    return ind <= parentIndent || /^-(\s|$)/.test(body) && ind <= parentIndent + 2 || (findMappingColon(body) >= 0 && ind <= parentIndent);
  }

  function flowComplete(text) {
    let depth = 0, quote = null;
    for (let i = 0; i < text.length; i++) {
      const c = text[i];
      if (quote) {
        if (quote === '"' && c === "\\") { i++; continue; }
        if (c === quote) { if (quote === "'" && text[i + 1] === "'") { i++; continue; } quote = null; }
      } else if (c === '"' || c === "'") quote = c;
      else if (c === "[" || c === "{") depth++;
      else if (c === "]" || c === "}") depth--;
    }
    return depth <= 0 && !quote;
  }

  function parseBlockScalar(state, header, cur, parentIndent) {
    const m = /^([|>])([1-9])?([+-])?([1-9])?\s*(#.*)?$/.exec(header);
    if (!m) throw new YamlError(`invalid block scalar header ${header}`, cur.no);
    const folded = m[1] === ">";
    const chomp = m[3] || "";
    const explicit = m[2] || m[4];
    state.pos++;
    const body = [];
    let blockIndent = explicit ? parentIndent + Number(explicit) + (parentIndent < 0 ? 1 : 0) : null;
    if (blockIndent !== null && parentIndent >= 0) blockIndent = Math.max(parentIndent, 0) + Number(explicit);
    while (state.pos < state.lines.length) {
      const text = state.lines[state.pos].text;
      if (text.trim() === "") { body.push(""); state.pos++; continue; }
      const ind = indentOf(text);
      if (blockIndent === null) {
        if (ind <= parentIndent) break;
        blockIndent = ind;
      }
      if (ind < blockIndent) break;
      body.push(text.slice(blockIndent));
      state.pos++;
    }
    // Trailing empty lines belong to the scalar only for chomping.
    let trailing = 0;
    while (body.length && body[body.length - 1] === "") { body.pop(); trailing++; }
    let value;
    if (!folded) value = body.join("\n");
    else {
      value = "";
      for (let i = 0; i < body.length; i++) {
        const line = body[i];
        if (i === 0) { value = line; continue; }
        const prev = body[i - 1];
        const indented = /^\s/.test(line) || /^\s/.test(prev);
        if (line === "") value += "\n";
        else if (prev === "" || indented) value += (prev === "" ? "" : "\n") + line;
        else value += " " + line;
      }
    }
    if (body.length === 0) return chomp === "+" ? "\n".repeat(trailing) : "";
    if (chomp === "-") return value;
    if (chomp === "+") return value + "\n" + "\n".repeat(trailing);
    return value + "\n";
  }

  function unquote(text, no) {
    text = text.trim();
    const q = text[0];
    if (text[text.length - 1] !== q || text.length < 2) throw new YamlError("unclosed quote", no);
    const inner = text.slice(1, -1);
    if (q === "'") return foldQuoted(inner).replace(/''/g, "'");
    let out = "";
    const folded = foldQuoted(inner, true);
    for (let i = 0; i < folded.length; i++) {
      const c = folded[i];
      if (c !== "\\") { out += c; continue; }
      const n = folded[++i];
      const simple = { "0": "\0", a: "\x07", b: "\b", t: "\t", "\t": "\t", n: "\n", v: "\v", f: "\f", r: "\r", e: "\x1b",
        " ": " ", '"': '"', "/": "/", "\\": "\\", N: "\x85", _: "\xa0", L: "\u2028", P: "\u2029" };
      if (n in simple) out += simple[n];
      else if (n === "x" || n === "u" || n === "U") {
        const len = { x: 2, u: 4, U: 8 }[n];
        out += String.fromCodePoint(parseInt(folded.substr(i + 1, len), 16));
        i += len;
      } else if (n === "\n") { /* escaped line break */ }
      else throw new YamlError(`unknown escape \\${n}`, no);
    }
    return out;
  }

  // Line breaks inside a quoted scalar fold to a space; an empty line is a newline.
  function foldQuoted(text) {
    if (!text.includes("\n")) return text;
    return text.split(/ *\n */).reduce((acc, part, i) => {
      if (i === 0) return part;
      if (part === "") return acc + "\n";
      return acc + (acc.endsWith("\n") ? "" : " ") + part;
    }, "");
  }

  class FlowReader {
    constructor(text, no, state) { this.t = text; this.i = 0; this.no = no; this.state = state || { anchors: {} }; }
    space() { while (this.i < this.t.length && /\s/.test(this.t[this.i])) this.i++; }
    fail(msg) { throw new YamlError(msg, this.no); }
    value() {
      this.space();
      const c = this.t[this.i];
      if (c === "[") return this.seq();
      if (c === "{") return this.map();
      if (c === '"' || c === "'") {
        const end = endOfQuoted(this.t, this.i);
        if (end < 0) this.fail("unclosed quote");
        const v = unquote(this.t.slice(this.i, end + 1), this.no);
        this.i = end + 1;
        return v;
      }
      if (c === "&" || c === "*") {
        const m = /^[&*]([^\s\[\]{},]+)/.exec(this.t.slice(this.i));
        if (!m) this.fail("expected an anchor or alias name");
        this.i += m[0].length;
        if (c === "*") return alias(this.state, m[1], this.no);
        const value = this.value();
        this.state.anchors[m[1]] = clone(value);
        return value;
      }
      if (c === "!") this.fail("tags are not supported");
      return resolve(this.plain());
    }
    plain() {
      const start = this.i;
      while (this.i < this.t.length) {
        const c = this.t[this.i];
        if (c === "," || c === "]" || c === "}" || c === "[" || c === "{") break;
        if (c === ":" && (this.i + 1 >= this.t.length || /[\s,\]}]/.test(this.t[this.i + 1]))) break;
        if (c === "#" && /\s/.test(this.t[this.i - 1] || "")) break;
        this.i++;
      }
      return this.t.slice(start, this.i).trim();
    }
    seq() {
      this.i++;
      const out = [];
      while (true) {
        this.space();
        if (this.t[this.i] === "]") { this.i++; return out; }
        const item = this.value();
        this.space();
        if (this.t[this.i] === ":") this.fail("a mapping inside [ ] needs { }");
        out.push(item);
        this.space();
        if (this.t[this.i] === ",") { this.i++; continue; }
        if (this.t[this.i] === "]") { this.i++; return out; }
        this.fail("expected , or ]");
      }
    }
    map() {
      this.i++;
      const out = {};
      while (true) {
        this.space();
        if (this.t[this.i] === "}") { this.i++; return out; }
        let key;
        const c = this.t[this.i];
        if (c === '"' || c === "'") {
          const end = endOfQuoted(this.t, this.i);
          if (end < 0) this.fail("unclosed quote");
          key = unquote(this.t.slice(this.i, end + 1), this.no);
          this.i = end + 1;
        } else {
          const k = resolve(this.plain());
          key = k === null ? "null" : String(k);
        }
        this.space();
        let value = null;
        if (this.t[this.i] === ":") { this.i++; this.space(); if (!/[,}]/.test(this.t[this.i])) value = this.value(); }
        if (Object.prototype.hasOwnProperty.call(out, key)) this.fail(`duplicate key '${key}'`);
        out[key] = value;
        this.space();
        if (this.t[this.i] === ",") { this.i++; continue; }
        if (this.t[this.i] === "}") { this.i++; return out; }
        this.fail("expected , or }");
      }
    }
  }

  /* ---------- Writing ---------- */

  const WIDTH = 100;

  function needsQuotes(s, flow) {
    if (s === "") return true;
    if (s !== s.trim()) return true;
    if (resolve(s) !== s) return true;          // would read back as a number, boolean or null
    if (/^[-?:,\[\]{}#&*!|>'"%@`]/.test(s)) return true;
    if (/: |:$| #|\n|\t/.test(s)) return true;
    if (flow && /[,\[\]{}?:]/.test(s)) return true;
    if (/^(?:---|\.\.\.)/.test(s)) return true;
    if (/[\x00-\x1f\x7f\u0085\u2028\u2029]/.test(s)) return true;
    return false;
  }

  function quote(s) {
    if (/[\x00-\x08\x0b-\x1f\x7f\u0085\u2028\u2029\n\t]/.test(s) || (s.includes("'") && s.includes('"'))) return JSON.stringify(s);
    if (s.includes("'") && !s.includes('"') && !s.includes("\\")) return '"' + s + '"';
    return "'" + s.replace(/'/g, "''") + "'";
  }

  function scalar(v, flow) {
    if (v === null || v === undefined) return "null";
    if (typeof v === "boolean") return v ? "true" : "false";
    if (typeof v === "number") {
      if (Number.isNaN(v)) return ".nan";
      if (!Number.isFinite(v)) return v > 0 ? ".inf" : "-.inf";
      const text = String(v);
      return /e/i.test(text) ? (Number.isInteger(v) ? BigInt(v).toString() : v.toFixed(20).replace(/0+$/, "")) : text;
    }
    const s = String(v);
    return needsQuotes(s, flow) ? quote(s) : s;
  }

  function isScalar(v) { return v === null || typeof v !== "object"; }
  function isMultiline(v) { return typeof v === "string" && v.includes("\n") && v.trim() !== ""; }

  function flowText(v) {
    if (isScalar(v)) return isMultiline(v) ? null : scalar(v, true);
    if (Array.isArray(v)) {
      const parts = v.map(flowText);
      return parts.includes(null) ? null : "[" + parts.join(", ") + "]";
    }
    const keys = Object.keys(v);
    const parts = keys.map(k => { const t = flowText(v[k]); return t === null ? null : scalar(k, true) + ": " + t; });
    return parts.includes(null) ? null : "{" + parts.join(", ") + "}";
  }

  function blockString(s, indent) {
    const pad = " ".repeat(indent);
    const chomp = s.endsWith("\n") ? (/\n\n$/.test(s) ? "+" : "") : "-";
    const lead = /^\s/.test(s) ? "2" : "";
    const body = (chomp === "" ? s.slice(0, -1) : chomp === "+" ? s.slice(0, -1) : s).split("\n");
    return "|" + lead + chomp + "\n" + body.map(l => (l === "" ? "" : pad + l)).join("\n");
  }

  // Write value as the text after "key:" or "- ". column is where that text starts.
  function writeValue(v, indent, column, flowFirst) {
    if (isScalar(v)) {
      if (isMultiline(v)) return " " + blockString(v, indent + 2);
      return " " + scalar(v, false);
    }
    const empty = Array.isArray(v) ? v.length === 0 : Object.keys(v).length === 0;
    if (empty) return Array.isArray(v) ? " []" : " {}";
    const nested = Array.isArray(v) && v.some(item => !isScalar(item));
    const flow = flowFirst && !nested ? flowText(v) : null;
    if (flow !== null && column + 1 + flow.length <= WIDTH) return " " + flow;
    return "\n" + writeBlock(v, indent + 2);
  }

  function writeBlock(v, indent, flowNested = true) {
    const pad = " ".repeat(indent);
    if (Array.isArray(v)) {
      return v.map(item => {
        if (!isScalar(item) && !Array.isArray(item) && Object.keys(item).length) {
          const keys = Object.keys(item);
          // A one-entry mapping whose value fits on the line stays on the dash line: "- Name: {...}".
          const lines = keys.map((k, i) => {
            const head = (i === 0 ? pad + "- " : pad + "  ") + scalar(k, false) + ":";
            return head + writeValue(item[k], indent + 2, head.length, flowNested);
          });
          return lines.join("\n");
        }
        if (Array.isArray(item) && item.length) {
          const flow = flowText(item);
          if (flow !== null && indent + 2 + flow.length <= WIDTH) return pad + "- " + flow;
          return pad + "-\n" + writeBlock(item, indent + 2);
        }
        if (isMultiline(item)) return pad + "- " + blockString(item, indent + 2);
        return pad + "- " + (isScalar(item) ? scalar(item, false) : (Array.isArray(item) ? "[]" : "{}"));
      }).join("\n");
    }
    return Object.keys(v).map(k => {
      const head = pad + scalar(k, false) + ":";
      return head + writeValue(v[k], indent, head.length, flowNested);
    }).join("\n");
  }

  function dump(value) {
    if (isScalar(value)) return scalar(value, false) + "\n";
    if (Array.isArray(value) ? !value.length : !Object.keys(value).length) return (Array.isArray(value) ? "[]" : "{}") + "\n";
    return writeBlock(value, 0) + "\n";
  }

  const api = { parse, dump, YamlError, needsQuotes, scalar };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.YAMLite = api;
})(typeof window !== "undefined" ? window : globalThis);
