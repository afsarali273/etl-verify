/* ETL Verify builder: a form and an editor for etl-verify checklist files, with templates and examples. */
(function () {
  "use strict";

  const DATA = JSON.parse(document.getElementById("data").textContent);
  const Y = window.YAMLite;
  const CHECKS = new Map(DATA.checks.map(c => [c.label.toLowerCase(), c]));
  const findCheck = name => CHECKS.get(String(name).trim().toLowerCase());
  const STORE = "etl-verify-builder:v1";
  const TOP_ORDER = ["name", "server", "database", "connection", "connections", "include", "source", "target", "tables",
    "key", "exclude", "parameters", "jobs", "templates", "tests", "navigation", "report", "settings"];
  const MODEL_HELP = {
    driver: "ODBC driver name", login_timeout: "Seconds to wait when connecting", query_timeout: "Seconds a query may run",
    authentication: "windows: your own sign-in. sql: a SQL login. driver: options you give the driver", user: "SQL login name",
    password_env: "Environment variable that holds the password. Never write the password in the file",
    encrypt: "Encrypt the connection", trust_server_certificate: "Accept a self-signed server certificate. Test servers only",
    isolation: "Read isolation. snapshot gives a consistent copy of a busy table", options: "Extra ODBC options",
    name: "SQL Agent job name, as etl-verify jobs lists it", step: "Start at this step", timeout: "Seconds to wait for it to finish",
    poll_interval: "Seconds between status checks", folder: "SSIS catalog folder", project: "SSIS project", package: "Package file, such as Load.dtsx",
    environment: "SSIS environment to use", parameters: "Package parameters. A value, or {param: name}", project_parameters: "Project parameters",
    use_32bit: "Run in 32-bit mode", sample_limit: "Findings kept per check in the report", directory: "Folder for reports",
    fetch_size: "Rows read per batch", work_directory: "Folder for temporary files when comparing large tables",
  };
  const GROUP_COLOR = { compare: "var(--g-compare)", quality: "var(--g-quality)", scd: "var(--g-scd)", design: "var(--g-design)", other: "var(--g-other)" };
  const STARTER = {
    name: "Customer load", server: "SQLHOST", database: "Warehouse",
    source: "stage.Customer", target: "dbo.Customer", key: "customer_id", exclude: ["loaded_at"],
    tests: ["Compare row counts", { "Compare rows": { columns: ["segment", "balance"] } }, "No duplicates",
      { "No null values": { columns: ["customer_id", "segment"] } }],
  };

  /* ---------- Small helpers ---------- */

  function h(tag, props, ...children) {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(props || {})) {
      if (v === undefined || v === null || v === false) continue;
      if (k === "class") el.className = v;
      else if (k === "text") el.textContent = v;
      else if (k === "html") el.innerHTML = v;
      else if (k === "style" && typeof v === "object") Object.assign(el.style, v);
      else if (k.startsWith("on")) el.addEventListener(k.slice(2).toLowerCase(), v);
      else if (k === "dataset") Object.assign(el.dataset, v);
      else if (v === true) el.setAttribute(k, "");
      else el.setAttribute(k, v);
    }
    for (const child of children.flat(Infinity)) {
      if (child === null || child === undefined || child === false) continue;
      el.append(child instanceof Node ? child : document.createTextNode(String(child)));
    }
    return el;
  }
  // replaceChildren would print null and nest arrays; this skips empty values.
  const fill = (el, ...kids) => el.replaceChildren(...kids.flat(Infinity).filter(k => k !== null && k !== undefined && k !== false).map(k => (k instanceof Node ? k : String(k))));
  const ICONS = {
    copy: '<path d="M7 7V5a2 2 0 0 1 2-2h6a2 2 0 0 1 2 2v6a2 2 0 0 1-2 2h-2"/><rect x="3" y="7" width="10" height="10" rx="2"/>',
    download: '<path d="M10 3v10m0 0-4-4m4 4 4-4M4 16h12"/>',
    plus: '<path d="M10 4v12M4 10h12"/>', up: '<path d="m5 12 5-5 5 5"/>', down: '<path d="m5 8 5 5 5-5"/>',
    trash: '<path d="M4 6h12M8 6V4h4v2m-6 0 1 10h6l1-10"/>', dup: '<rect x="7" y="7" width="10" height="10" rx="2"/><path d="M13 7V5a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v6a2 2 0 0 0 2 2h2"/>',
    chev: '<path d="m8 5 5 5-5 5"/>', open: '<path d="M4 6a2 2 0 0 1 2-2h3l2 2h4a2 2 0 0 1 2 2v6a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2z"/>',
    undo: '<path d="M8 5 4 9l4 4"/><path d="M4 9h8a4 4 0 0 1 0 8h-2"/>', redo: '<path d="m12 5 4 4-4 4"/><path d="M16 9H8a4 4 0 0 0 0 8h2"/>',
    x: '<path d="m5 5 10 10M15 5 5 15"/>', file: '<path d="M6 3h6l4 4v10H6z"/><path d="M12 3v4h4"/>', wand: '<path d="m4 16 9-9m2-4v3m-1.5-1.5h3M16 9v2m-1-1h2M8 4v2M7 5h2"/>',
    search: '<circle cx="9" cy="9" r="5"/><path d="m13 13 4 4"/>', collapse: '<path d="M5 8h10M5 12h10"/>', play: '<path d="M6 4l10 6-10 6z"/>',
  };
  const icon = name => {
    const span = document.createElement("span");
    span.style.display = "contents";
    span.innerHTML = `<svg viewBox="0 0 20 20" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ICONS[name]}</svg>`;
    return span.firstChild;
  };
  const button = (label, opts = {}) => h("button", { type: "button", class: "btn " + (opts.cls || ""), title: opts.title, "aria-label": opts.aria || opts.title, onclick: opts.onclick, disabled: opts.disabled },
    opts.icon ? icon(opts.icon) : null, label);
  const clone = v => (v === undefined ? undefined : JSON.parse(JSON.stringify(v)));
  const isObj = v => v !== null && typeof v === "object" && !Array.isArray(v);
  const escapeHtml = s => String(s).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const asList = v => (v === undefined || v === null || v === "" ? [] : Array.isArray(v) ? v : [v]);
  const slug = s => (String(s || "checks").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || "checks");

  function typed(text) {
    const t = String(text).trim();
    if (t === "") return "";
    if (/^-?(0|[1-9]\d*)$/.test(t)) return Number(t);
    if (/^-?(0|[1-9]\d*)?\.\d+$/.test(t)) return Number(t);
    if (t === "true" || t === "false") return t === "true";
    if (t === "null") return null;
    return text;
  }
  const show = v => (v === null ? "null" : v === undefined ? "" : String(v));

  let toastTimer;
  function toast(message) {
    const el = document.getElementById("toast");
    el.textContent = message;
    el.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.remove("show"), 1800);
  }

  async function copyText(text, what = "Copied") {
    try {
      await navigator.clipboard.writeText(text);
    } catch (e) {
      const area = h("textarea", { style: { position: "fixed", opacity: "0" } });
      area.value = text;
      document.body.append(area);
      area.select();
      document.execCommand("copy");
      area.remove();
    }
    toast(what);
  }

  function download(name, text) {
    const type = name.endsWith(".json") ? "application/json" : "text/yaml";
    const url = URL.createObjectURL(new Blob([text], { type: type + ";charset=utf-8" }));
    const a = h("a", { href: url, download: name });
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    toast(`Downloaded ${name}`);
  }

  /* ---------- Syntax highlighting ---------- */

  const SQL_WORDS = /\b(SELECT|FROM|WHERE|AND|OR|NOT|IN|EXISTS|JOIN|LEFT|RIGHT|INNER|OUTER|FULL|CROSS|APPLY|ON|GROUP|BY|ORDER|HAVING|AS|IS|NULL|CASE|WHEN|THEN|ELSE|END|COUNT|SUM|MAX|MIN|AVG|DISTINCT|TOP|UNION|ALL|WITH|OVER|PARTITION|INTERSECT|EXCEPT|LIKE|BETWEEN|CAST|CONVERT|COALESCE|NULLIF|ISNULL|LTRIM|RTRIM|TRIM|LEN|ROW_NUMBER|LAG|LEAD|DATEADD|DATEDIFF|SYSUTCDATETIME|GETDATE|ASC|DESC)\b/gi;

  function hlSql(text) {
    let out = "";
    const re = /('(?:[^']|'')*'?)|(--.*$)|(\?)|(\b\d+(?:\.\d+)?\b)|([A-Za-z_][\w]*)|([^'\-?\dA-Za-z_]+|-)/g;
    let m;
    while ((m = re.exec(text))) {
      if (m[1]) out += `<span class="t-str">${escapeHtml(m[1])}</span>`;
      else if (m[2]) out += `<span class="t-com">${escapeHtml(m[2])}</span>`;
      else if (m[3]) out += `<span class="t-q">?</span>`;
      else if (m[4]) out += `<span class="t-num">${m[4]}</span>`;
      else if (m[5]) out += SQL_WORDS.test(m[5]) ? `<span class="t-kw">${m[5]}</span>` : escapeHtml(m[5]);
      else out += escapeHtml(m[6]);
      SQL_WORDS.lastIndex = 0;
    }
    return out;
  }

  function hlScalar(word) {
    if (/^(true|false|yes|no|on|off|True|False|TRUE|FALSE|null|Null|NULL|~)$/.test(word)) return `<span class="t-bool">${escapeHtml(word)}</span>`;
    if (/^[-+]?(\d[\d_]*)(\.\d*)?$/.test(word)) return `<span class="t-num">${escapeHtml(word)}</span>`;
    return placeholders(escapeHtml(word));
  }
  const placeholders = s => s.replace(/\{\{\s*[\w.-]+\s*\}\}/g, m => `<span class="t-ph">${m}</span>`).replace(/(^|\s)\?(?=\s|$|,|\))/g, '$1<span class="t-q">?</span>');

  // Highlight the value part of a YAML line, including flow collections.
  function hlYamlValue(s) {
    let out = "", i = 0;
    while (i < s.length) {
      const c = s[i];
      if (c === "#" && (i === 0 || /\s/.test(s[i - 1]))) { out += `<span class="t-com">${escapeHtml(s.slice(i))}</span>`; break; }
      if (c === '"' || c === "'") {
        let j = i + 1;
        while (j < s.length) {
          if (c === '"' && s[j] === "\\") { j += 2; continue; }
          if (s[j] === c) { if (c === "'" && s[j + 1] === "'") { j += 2; continue; } break; }
          j++;
        }
        const str = s.slice(i, j + 1);
        const after = s.slice(j + 1).match(/^\s*:(\s|$)/);
        out += after ? `<span class="t-key">${escapeHtml(str)}</span>` : `<span class="t-str">${placeholders(escapeHtml(str))}</span>`;
        i = j + 1;
        continue;
      }
      if ("[]{},".includes(c)) { out += `<span class="t-pun">${c}</span>`; i++; continue; }
      if (/\s/.test(c)) { out += c; i++; continue; }
      let j = i;
      while (j < s.length && !"[]{},".includes(s[j]) && !(s[j] === ":" && /\s|$/.test(s[j + 1] || "")) && !(s[j] === "#" && /\s/.test(s[j - 1] || ""))) j++;
      const word = s.slice(i, j);
      if (s[j] === ":" ) { out += `<span class="t-key">${escapeHtml(word.trimEnd())}</span>${escapeHtml(word.slice(word.trimEnd().length))}<span class="t-pun">:</span>`; i = j + 1; continue; }
      const trimmed = word.trimEnd();
      out += hlScalar(trimmed) + escapeHtml(word.slice(trimmed.length));
      i = j;
    }
    return out;
  }

  function hlYaml(text) {
    const lines = text.split("\n");
    let block = -1;
    return lines.map(line => {
      const indent = line.length - line.trimStart().length;
      if (block >= 0) {
        if (line.trim() === "" || indent > block) return `<span class="t-block">${hlSql(line)}</span>`;
        block = -1;
      }
      if (/^\s*#/.test(line)) return `<span class="t-com">${escapeHtml(line)}</span>`;
      const m = /^(\s*)((?:-\s+)*)(.*)$/.exec(line);
      let out = m[1] + (m[2] ? `<span class="t-dash">${escapeHtml(m[2])}</span>` : "");
      const rest = m[3];
      const km = /^((?:"[^"]*"|'[^']*'|[^\s#'"\[{][^#]*?))(\s*):(\s+|$)(.*)$/.exec(rest);
      if (km && !/^[\[{]/.test(rest)) {
        out += `<span class="t-key">${escapeHtml(km[1])}</span>${km[2]}<span class="t-pun">:</span>${km[3]}`;
        const value = km[4];
        if (/^[|>][-+0-9]*\s*(#.*)?$/.test(value)) {
          block = m[1].length + m[2].length;
          return out + `<span class="t-pun">${escapeHtml(value)}</span>`;
        }
        return out + hlYamlValue(value);
      }
      return out + hlYamlValue(rest);
    }).join("\n");
  }

  function hlJson(text) {
    return escapeHtml(text).replace(/(&quot;(?:[^&\\]|\\.|&(?!quot;))*?&quot;)(\s*:)?|\b(true|false|null)\b|(-?\b\d+(?:\.\d+)?(?:[eE][-+]?\d+)?\b)|([{}\[\],])/g,
      (all, str, colon, lit, num, pun) => str ? (colon ? `<span class="t-key">${str}</span>${colon}` : `<span class="t-str">${str}</span>`)
        : lit ? `<span class="t-bool">${lit}</span>` : num ? `<span class="t-num">${num}</span>` : `<span class="t-pun">${pun}</span>`);
  }

  function hlConsole(text) {
    return text.split("\n").map(line => {
      const e = escapeHtml(line);
      return e.replace(/^(etl-verify)(\s+)([\w-]+)/, '<span class="t-num">$1</span>$2<span class="t-key" style="color:#7cc4f0">$3</span>')
        .replace(/(\s)(--[\w-]+)/g, '$1<span style="color:#f3c78a">$2</span>')
        .replace(/(&quot;[^&]*?&quot;)/g, '<span style="color:#a7e3b5">$1</span>');
    }).join("\n");
  }

  /* ---------- Code editor ---------- */

  class CodeEditor {
    constructor({ readOnly = false, onInput = null, lang = "yaml", value = "" } = {}) {
      this.lang = lang;
      this.onInput = onInput;
      this.gutter = h("div", { class: "gutter", "aria-hidden": "true" });
      this.code = h("code");
      this.pre = h("pre", { "aria-hidden": "true" }, this.code);
      this.area = h("textarea", { spellcheck: "false", autocapitalize: "off", autocomplete: "off", "aria-label": "File text", wrap: "off" });
      this.surface = h("div", { class: "surface" }, this.pre, this.area);
      this.el = h("div", { class: "code" + (readOnly ? " readonly" : "") }, this.gutter, this.surface);
      this.errorLine = null;
      this.area.addEventListener("input", () => { this.paint(); if (this.onInput) this.onInput(this.area.value); });
      this.area.addEventListener("keydown", e => this.keys(e));
      this.setValue(value, lang);
    }
    setValue(text, lang = this.lang) {
      this.lang = lang;
      if (this.area.value !== text) {
        const { selectionStart, selectionEnd } = this.area;
        const focused = document.activeElement === this.area;
        this.area.value = text;
        if (focused) this.area.setSelectionRange(Math.min(selectionStart, text.length), Math.min(selectionEnd, text.length));
      }
      this.paint();
    }
    get value() { return this.area.value; }
    markError(line) { this.errorLine = line; this.paint(); }
    paint() {
      const text = this.area.value;
      const painter = { yaml: hlYaml, json: hlJson, console: hlConsole, sql: hlSql }[this.lang] || escapeHtml;
      let html = painter(text);
      const lines = text.split("\n");
      if (this.errorLine) {
        const parts = html.split("\n");
        if (parts[this.errorLine - 1] !== undefined) parts[this.errorLine - 1] = `<span class="errline">${parts[this.errorLine - 1] || " "}</span>`;
        html = parts.join("\n");
      }
      this.code.innerHTML = html + "\n";
      this.gutter.innerHTML = lines.map((_, i) => (i + 1 === this.errorLine ? `<span class="err">${i + 1}</span>` : i + 1)).join("\n");
      const longest = lines.reduce((m, l) => Math.max(m, l.length), 0);
      this.area.style.minWidth = `calc(${longest + 4}ch + 32px)`;
      this.pre.style.minWidth = this.area.style.minWidth;
      this.area.style.height = this.pre.offsetHeight ? this.pre.offsetHeight + "px" : "";
    }
    keys(e) {
      const a = this.area;
      if (e.key === "Tab" && !e.altKey && !e.ctrlKey && !e.metaKey) {
        e.preventDefault();
        const start = a.selectionStart, end = a.selectionEnd, v = a.value;
        const lineStart = v.lastIndexOf("\n", start - 1) + 1;
        if (e.shiftKey) {
          const block = v.slice(lineStart, end);
          const changed = block.replace(/^ {1,2}/gm, "");
          a.setRangeText(changed, lineStart, end, "end");
          a.setSelectionRange(Math.max(lineStart, start - (block.length - changed.length > 0 ? 2 : 0)), lineStart + changed.length);
        } else if (start !== end && v.slice(start, end).includes("\n")) {
          const block = v.slice(lineStart, end);
          const changed = block.replace(/^/gm, "  ");
          a.setRangeText(changed, lineStart, end, "end");
          a.setSelectionRange(start + 2, lineStart + changed.length);
        } else a.setRangeText("  ", start, end, "end");
        a.dispatchEvent(new Event("input"));
      } else if (e.key === "Enter" && !e.ctrlKey && !e.metaKey) {
        e.preventDefault();
        const start = a.selectionStart, v = a.value;
        const line = v.slice(v.lastIndexOf("\n", start - 1) + 1, start);
        let pad = line.match(/^\s*/)[0];
        if (this.lang === "yaml") {
          if (/:\s*(\|[-+]?|>[-+]?)?\s*$/.test(line)) pad += "  ";
          else if (/^\s*- /.test(line) && line.trim() !== "-") pad = line.match(/^\s*/)[0] + "  ";
        } else if (/[\[{]\s*$/.test(line)) pad += "  ";
        a.setRangeText("\n" + pad, start, a.selectionEnd, "end");
        a.dispatchEvent(new Event("input"));
      } else if (e.key === "Escape") a.blur();
    }
  }

  /* ---------- State ---------- */

  const state = {
    doc: clone(STARTER), format: "yaml", file: "customer-load.yaml",
    collapsed: new Set(), past: [], future: [], fresh: null, editorError: null, foreign: null,
  };

  function load() {
    try {
      const saved = JSON.parse(localStorage.getItem(STORE) || "null");
      if (saved && isObj(saved.doc)) Object.assign(state, { doc: saved.doc, format: saved.format || "yaml", file: saved.file || "checks.yaml" });
    } catch (e) { /* a broken draft starts fresh */ }
  }
  function save() {
    try { localStorage.setItem(STORE, JSON.stringify({ doc: state.doc, format: state.format, file: state.file })); } catch (e) { /* private mode */ }
  }

  let historyTimer = null, lastSnapshot = JSON.stringify(state.doc);
  function remember(immediate) {
    const push = () => {
      const now = JSON.stringify(state.doc);
      if (now === lastSnapshot) return;
      state.past.push(lastSnapshot);
      if (state.past.length > 100) state.past.shift();
      state.future = [];
      lastSnapshot = now;
      updateHistoryButtons();
    };
    clearTimeout(historyTimer);
    if (immediate) push(); else historyTimer = setTimeout(push, 500);
  }
  function undo() {
    clearTimeout(historyTimer);
    const now = JSON.stringify(state.doc);
    if (now !== lastSnapshot) { state.past.push(lastSnapshot); }
    if (!state.past.length) return;
    state.future.push(now);
    lastSnapshot = state.past.pop();
    state.doc = JSON.parse(lastSnapshot);
    changed("all", { skipHistory: true });
  }
  function redo() {
    if (!state.future.length) return;
    state.past.push(JSON.stringify(state.doc));
    lastSnapshot = state.future.pop();
    state.doc = JSON.parse(lastSnapshot);
    changed("all", { skipHistory: true });
  }

  /* ---------- Document helpers ---------- */

  const isChecklist = doc => isObj(doc) && !("version" in doc) && !("generate" in doc) && !("checks" in doc);

  function tableAliases(doc) {
    const out = [];
    if (doc.source) out.push("source");
    if (doc.target) out.push("target");
    for (const k of Object.keys(isObj(doc.tables) ? doc.tables : {})) if (!out.includes(k)) out.push(k);
    return out;
  }
  const connectionNames = doc => ["database", ...Object.keys(isObj(doc.connections) ? doc.connections : {})];
  const parameterNames = doc => Object.keys(isObj(doc.parameters) ? doc.parameters : {});
  const customRules = doc => (isObj(doc.templates) ? doc.templates : {});

  function entryName(entry) {
    if (typeof entry === "string") return entry;
    if (isObj(entry) && Object.keys(entry).length === 1) return Object.keys(entry)[0];
    return null;
  }
  function entryOptions(entry) {
    if (!isObj(entry)) return {};
    const value = Object.values(entry)[0];
    const check = findCheck(Object.keys(entry)[0]);
    if (isObj(value)) return value;
    if (value === null || value === undefined) return {};
    return check && check.short ? { [check.short]: value } : { value };
  }
  function makeEntry(name, options) {
    const keys = Object.keys(options);
    if (!keys.length) return name;
    const check = findCheck(name);
    if (check && keys.length === 1 && keys[0] === check.short && Array.isArray(options[keys[0]]) && options[keys[0]].length) return { [name]: options[keys[0]] };
    return { [name]: options };
  }

  // Put keys in a stable, readable order.
  function ordered(doc) {
    if (!isChecklist(doc)) return doc;
    const out = {};
    for (const k of TOP_ORDER) if (k in doc) out[k] = doc[k];
    for (const k of Object.keys(doc)) if (!(k in out)) out[k] = doc[k];
    if (Array.isArray(out.tests)) {
      out.tests = out.tests.map(entry => {
        const name = entryName(entry);
        const check = name && findCheck(name);
        if (!check || !isObj(entry) || !isObj(entry[name])) return entry;
        const order = ["title", ...check.fields.map(f => f.name)];
        const opts = entry[name], sorted = {};
        for (const k of order) if (k in opts) sorted[k] = opts[k];
        for (const k of Object.keys(opts)) if (!(k in sorted)) sorted[k] = opts[k];
        return { [name]: sorted };
      });
    }
    return out;
  }

  function serialize(doc = state.doc, format = state.format) {
    const value = ordered(doc);
    return format === "json" ? JSON.stringify(value, null, 2) + "\n" : Y.dump(value);
  }

  /* ---------- Problems ---------- */

  function problems(doc) {
    const list = [];
    const add = (sev, text, test) => list.push({ sev, text, test });
    if (!isChecklist(doc)) return list;
    for (const k of ["name", "server", "database"]) if (doc[k] === undefined || doc[k] === "" || doc[k] === null) add("err", `The file needs a ${k}.`);
    const aliases = tableAliases(doc);
    const params = parameterNames(doc);
    const rules = customRules(doc);
    const hasKey = asList(doc.key).length > 0;
    const usesParam = (value, where, i) => {
      const walk = v => {
        if (Array.isArray(v)) v.forEach(walk);
        else if (isObj(v)) {
          if (Object.keys(v).length === 1 && typeof v.param === "string" && !params.includes(v.param)) add("err", `${where} uses parameter '${v.param}', which is not under parameters.`, i);
          else Object.values(v).forEach(walk);
        }
      };
      walk(value);
    };
    for (const [alias, table] of Object.entries({ source: doc.source, target: doc.target, ...(isObj(doc.tables) ? doc.tables : {}) })) {
      if (table === undefined || table === null) continue;
      if (typeof table === "string") {
        if (table.startsWith("snapshot:")) { if (!/\.snap$/.test(table.trim())) add("err", `Table ${alias}: a snapshot file name ends in .snap.`); }
        else if (!/^[^.\s][^.]*(\.[^.\s][^.]*)?$/.test(table.trim())) add("err", `Table ${alias}: write table or schema.table.`);
      } else if (isObj(table) && table.connection && !connectionNames(doc).includes(table.connection)) add("err", `Table ${alias} uses connection '${table.connection}', which is not defined.`);
    }
    usesParam(doc.jobs, "A job");
    if (Array.isArray(doc.jobs) && doc.jobs.length) add("warn", "The file starts jobs or packages. They change data and run only with --start-jobs.");
    const tests = Array.isArray(doc.tests) ? doc.tests : [];
    if (!tests.length && !doc.navigation) add("info", "Add at least one check.");
    tests.forEach((entry, i) => {
      const name = entryName(entry);
      const n = `Check ${i + 1}`;
      if (!name) return add("err", `${n}: write one check name, followed by its settings.`, i);
      const check = findCheck(name);
      const opts = entryOptions(entry);
      if (!check) {
        if (!rules[name]) add("err", `${n}: '${name}' is not a check or one of your rules.`, i);
        return;
      }
      const label = `${n} (${check.label})`;
      const fieldNames = new Set(check.fields.map(f => f.name));
      for (const key of Object.keys(opts)) if (!fieldNames.has(key) && key !== "title") add("err", `${label}: unknown setting '${key}'.`, i);
      for (const f of check.fields) {
        const v = opts[f.name];
        const empty = v === undefined || v === null || v === "" || (Array.isArray(v) && !v.length);
        if (f.required === true && empty) add("err", `${label}: ${f.name} is required.`, i);
        if (f.required === "file" && empty && !hasKey) add("err", `${label}: needs ${f.name}, or a key for the whole file.`, i);
      }
      for (const role of ["source", "target", "table"]) {
        if (!fieldNames.has(role)) continue;
        const value = opts[role] !== undefined ? opts[role] : role === "table" ? (doc.target ? "target" : "source") : role;
        if (!aliases.includes(value)) add("err", `${label}: ${role} '${value}' is not a table in this file. Set ${role === "table" ? "a source or target" : role} first.`, i);
      }
      if (fieldNames.has("connection") && opts.connection && !connectionNames(doc).includes(opts.connection)) add("err", `${label}: unknown connection '${opts.connection}'.`, i);
      if (opts.where !== undefined && opts.inputs !== undefined) add("err", `${label}: use where for one shared filter, or inputs for separate filters, not both.`, i);
      if (opts.params && !("where" in opts) && fieldNames.has("where")) add("err", `${label}: params need a where filter.`, i);
      for (const f of check.fields) if (f.required !== true && opts[f.name] === "") add("err", `${label}: ${f.name} is empty. Fill it in or remove it.`, i);
      for (const [role, scope] of Object.entries(isObj(opts.inputs) ? opts.inputs : {})) {
        if (!isObj(scope) || !Object.keys(scope).length) add("err", `${label}: the ${role} filter is empty. Fill it in or remove it.`, i);
        else for (const k of ["where", "query"]) if (scope[k] === "") add("err", `${label}: the ${role} ${k} is empty. Fill it in or remove it.`, i);
      }
      if (opts.where !== undefined && ["source", "target"].some(r => fieldNames.has(r) && String(doc[opts[r] || r] || "").startsWith("snapshot:")))
        add("err", `${label}: a snapshot cannot be filtered in a check. Filter only the live table with inputs.`, i);
      if (typeof opts.minimum === "number" && typeof opts.maximum === "number" && opts.minimum > opts.maximum) add("err", `${label}: minimum is above maximum.`, i);
      for (const c of ["inserted", "updated", "deleted", "unchanged"]) {
        const e = opts[c];
        if (isObj(e) && !("param" in e)) {
          if (("query" in e) === ("minimum" in e || "maximum" in e)) add("err", `${label}: ${c} needs a range or a query, not both.`, i);
          if (typeof e.minimum === "number" && typeof e.maximum === "number" && e.minimum > e.maximum) add("err", `${label}: ${c} minimum is above maximum.`, i);
        }
      }
      for (const sql of [opts.where, opts.query, ...Object.values(isObj(opts.inputs) ? opts.inputs : {}).flatMap(s => [s && s.where, s && s.query])]) {
        if (typeof sql === "string" && /;\s*\S|\b(insert|update|delete|merge|drop|alter|truncate|create|exec|execute)\b/i.test(sql.replace(/'(?:[^']|'')*'/g, "''")))
          add("err", `${label}: SQL may only read. etl-verify refuses anything that changes data.`, i);
      }
      usesParam(opts, label, i);
      if (opts.enabled === false) add("info", `${label} is turned off.`, i);
    });
    return list;
  }

  /* ---------- Widgets ---------- */

  function chipsInput(values, onChange, { placeholder = "Type and press Enter", typedValues = false } = {}) {
    const wrap = h("div", { class: "chips" });
    const input = h("input", { placeholder, "aria-label": placeholder });
    const draw = () => {
      fill(wrap, ...values.map((v, i) => h("span", { class: "chip" }, show(v),
        h("button", { type: "button", "aria-label": `Remove ${show(v)}`, onclick: e => { e.stopPropagation(); values.splice(i, 1); onChange(values.slice()); draw(); input.focus(); } }, "×"))), input);
    };
    const commit = () => {
      const parts = input.value.split(",").map(s => s.trim()).filter(Boolean);
      if (!parts.length) return;
      for (const p of parts) values.push(typedValues ? typed(p) : p);
      input.value = "";
      onChange(values.slice());
      draw();
      input.focus();
    };
    input.addEventListener("keydown", e => {
      if (e.key === "Enter" || e.key === ",") { e.preventDefault(); commit(); }
      else if (e.key === "Backspace" && !input.value && values.length) { values.pop(); onChange(values.slice()); draw(); input.focus(); }
    });
    input.addEventListener("blur", commit);
    input.addEventListener("paste", () => setTimeout(commit, 0));
    wrap.addEventListener("click", () => input.focus());
    values = values.slice();
    draw();
    return wrap;
  }

  function textArea(value, onInput, { placeholder = "", rows = 3, mono = true } = {}) {
    const area = h("textarea", { class: "input" + (mono ? " mono" : ""), rows, placeholder, spellcheck: "false" });
    area.value = value === undefined || value === null ? "" : String(value);
    const grow = () => { area.style.height = "auto"; area.style.height = Math.min(area.scrollHeight + 2, 360) + "px"; };
    area.addEventListener("input", () => { grow(); onInput(area.value); });
    requestAnimationFrame(grow);
    return area;
  }

  function textInput(value, onInput, { placeholder = "", mono = false, type = "text" } = {}) {
    const el = h("input", { class: "input" + (mono ? " mono" : ""), type, placeholder, spellcheck: "false" });
    el.value = value === undefined || value === null ? "" : String(value);
    el.addEventListener("input", () => onInput(el.value));
    return el;
  }

  function selectInput(value, options, onChange, { blank = null } = {}) {
    const el = h("select", { class: "input" });
    if (blank !== null) el.append(h("option", { value: "" }, blank));
    for (const o of options) el.append(h("option", { value: String(o) }, String(o)));
    if (value !== undefined && value !== null && !options.map(String).includes(String(value))) el.append(h("option", { value: String(value) }, `${value} (not defined)`));
    el.value = value === undefined || value === null ? "" : String(value);
    el.addEventListener("change", () => onChange(el.value));
    return el;
  }

  function toggleInput(checked, onChange, label = "") {
    const input = h("input", { type: "checkbox" });
    input.checked = !!checked;
    input.addEventListener("change", () => onChange(input.checked));
    return h("label", { class: "toggle" }, input, h("span", { class: "track" }), label);
  }

  function segmented(options, value, onChange) {
    return h("div", { class: "seg", role: "group" }, options.map(([v, label]) =>
      h("button", { type: "button", "aria-pressed": String(v === value), onclick: () => onChange(v) }, label)));
  }

  function paramList(values, onChange, doc) {
    const list = asList(values).slice();
    const box = h("div", { class: "stack" });
    const draw = () => {
      fill(box, ...list.map((v, i) => {
        const isParam = isObj(v) && "param" in v;
        const field = isParam
          ? selectInput(v.param, parameterNames(doc), name => { list[i] = { param: name }; onChange(list.slice()); }, { blank: "Choose a parameter" })
          : textInput(show(v), t => { list[i] = typed(t); onChange(list.slice()); }, { placeholder: "Value, such as 42 or 2026-01-01", mono: true });
        return h("div", { class: "row" },
          h("span", { class: "badge", style: { minWidth: "22px", justifyContent: "center" } }, `?${i + 1}`),
          segmented([["value", "Value"], ["param", "Parameter"]], isParam ? "param" : "value", mode => {
            list[i] = mode === "param" ? { param: parameterNames(doc)[0] || "" } : "";
            onChange(list.slice()); draw();
          }),
          field,
          button("", { cls: "icon ghost", icon: "x", title: `Remove value ${i + 1}`, onclick: () => { list.splice(i, 1); onChange(list.slice()); draw(); } }));
      }), button("Add a value for the next ?", { cls: "sm", icon: "plus", onclick: () => { list.push(""); onChange(list.slice()); draw(); } }));
    };
    draw();
    return box;
  }

  function yamlBox(value, onChange, placeholder) {
    const area = textArea(value === undefined ? "" : (isObj(value) || Array.isArray(value) ? Y.dump(value).trimEnd() : show(value)), text => {
      if (!text.trim()) { area.classList.remove("invalid"); msg.textContent = ""; onChange(undefined); return; }
      try { const v = Y.parse(text); area.classList.remove("invalid"); msg.textContent = ""; onChange(v); }
      catch (e) { area.classList.add("invalid"); msg.textContent = e.message; }
    }, { placeholder, rows: 3 });
    const msg = h("div", { class: "help", style: { color: "var(--err)" } });
    return h("div", { class: "stack" }, area, msg);
  }

  function inputsEditor(value, onChange, check, doc) {
    const inputs = isObj(value) ? clone(value) : {};
    const box = h("div", { class: "stack" });
    const roles = check.roles.length ? check.roles : ["table"];
    const draw = () => {
      const panels = roles.filter(r => isObj(inputs[r])).map(role => {
        const scope = inputs[role];
        const set = (k, v) => { if (v === undefined || v === "" || (Array.isArray(v) && !v.length)) delete scope[k]; else scope[k] = v; onChange(clone(inputs)); };
        const parts = [];
        parts.push(h("div", { class: "field wide" }, h("label", {}, "Filter (where)"),
          textArea(scope.where, v => set("where", v), { placeholder: "is_current = 1", rows: 1 })));
        if ("where" in scope || scope.params) parts.push(h("div", { class: "field wide" }, h("label", {}, "Values for the filter's ? marks"), paramList(scope.params, v => set("params", v), doc)));
        if ("query" in scope) {
          parts.push(h("div", { class: "field wide" }, h("label", {}, "Query instead of the table"), textArea(scope.query, v => set("query", v), { placeholder: "SELECT customer_id, SUM(amount) AS amount FROM ... GROUP BY customer_id", rows: 3 })));
          parts.push(h("div", { class: "field wide" }, h("label", {}, "Values for the query's ? marks"), paramList(scope.query_params, v => set("query_params", v), doc)));
        }
        return h("div", { class: "sub" },
          h("div", { class: "sub-head" }, h("span", { class: "badge accent" }, role), "Read only some rows of this table", h("span", { class: "spacer" }),
            !("query" in scope) ? button("Use a query", { cls: "sm ghost", onclick: () => { if (!scope.where) delete scope.where; scope.query = ""; onChange(clone(inputs)); draw(); } }) : null,
            button("", { cls: "icon ghost", icon: "x", title: `Remove the ${role} filter`, onclick: () => { delete inputs[role]; onChange(Object.keys(inputs).length ? clone(inputs) : undefined); draw(); } })),
          h("div", { class: "fields" }, parts));
      });
      const free = roles.filter(r => !isObj(inputs[r]));
      fill(box, ...panels, free.length ? h("div", { class: "row" }, free.map(r =>
        button(`Filter the ${r}`, { cls: "sm", icon: "plus", onclick: () => { inputs[r] = { where: "" }; onChange(clone(inputs)); draw(); } }))) : null);
    };
    draw();
    return box;
  }

  function matchEditor(value, onChange, check) {
    const match = isObj(value) ? clone(value) : {};
    const box = h("div", { class: "stack" });
    const opts = check.matchOptions;
    const draw = () => {
      const rows = Object.keys(match).map(pattern => {
        const o = match[pattern] = isObj(match[pattern]) ? match[pattern] : {};
        const set = (k, v) => { if (v === undefined || v === "" || v === false) delete o[k]; else o[k] = v; onChange(clone(match)); };
        const name = textInput(pattern, t => {
          if (!t || (t !== pattern && t in match)) { name.classList.add("invalid"); return; }
          name.classList.remove("invalid");
          const entries = Object.entries(match).map(([k, v]) => [k === pattern ? t : k, v]);
          for (const k of Object.keys(match)) delete match[k];
          for (const [k, v] of entries) match[k] = v;
          pattern = t; onChange(clone(match));
        }, { placeholder: "Column, or a pattern such as amount_*", mono: true });
        const controls = [];
        if (opts.includes("trim")) controls.push(h("div", { class: "field" }, h("label", {}, "Trim spaces"), selectInput(o.trim, ["trailing", "both"], v => set("trim", v || undefined), { blank: "No" })));
        if (opts.includes("tolerance")) controls.push(h("div", { class: "field" }, h("label", {}, "Number tolerance"), textInput(o.tolerance, v => set("tolerance", v === "" ? undefined : Number(v)), { type: "number", placeholder: "0.01" })));
        if (opts.includes("time_tolerance_ms")) controls.push(h("div", { class: "field" }, h("label", {}, "Time tolerance (ms)"), textInput(o.time_tolerance_ms, v => set("time_tolerance_ms", v === "" ? undefined : Number(v)), { type: "number", placeholder: "3" })));
        if (opts.includes("ignore_case")) controls.push(h("div", { class: "field" }, h("label", {}, " "), toggleInput(o.ignore_case, v => set("ignore_case", v), "Ignore case")));
        if (opts.includes("blank_is_null")) controls.push(h("div", { class: "field" }, h("label", {}, " "), toggleInput(o.blank_is_null, v => set("blank_is_null", v), "Blank equals NULL")));
        return h("div", { class: "sub" }, h("div", { class: "row", style: { marginBottom: "8px" } }, name,
          button("", { cls: "icon ghost", icon: "x", title: "Remove this rule", onclick: () => { delete match[pattern]; onChange(Object.keys(match).length ? clone(match) : undefined); draw(); } })),
          h("div", { class: "mini-grid" }, controls));
      });
      fill(box, ...rows, button("Add a column rule", { cls: "sm", icon: "plus", onclick: () => {
        let k = "column", n = 2; while (k in match) k = `column${n++}`;
        match[k] = {}; onChange(clone(match)); draw();
      } }));
    };
    draw();
    return box;
  }

  function expectedEditor(value, onChange, doc) {
    const mode = value === undefined ? "number" : typeof value === "number" ? "number" : isObj(value) && "param" in value ? "param" : isObj(value) && "query" in value ? "query" : "range";
    const box = h("div", { class: "stack" });
    const draw = (m, v) => {
      const set = nv => { v = nv; onChange(nv); };
      let body;
      if (m === "number") body = textInput(typeof v === "number" ? v : "", t => set(t === "" ? undefined : Math.max(0, Math.round(Number(t)))), { type: "number", placeholder: "Exact number of rows, such as 0" });
      else if (m === "param") body = selectInput(isObj(v) ? v.param : "", parameterNames(doc), p => set(p ? { param: p } : undefined), { blank: "Choose a parameter" });
      else if (m === "range") {
        const r = isObj(v) && !("query" in v) && !("param" in v) ? clone(v) : {};
        const upd = (k, t) => { if (t === "") delete r[k]; else r[k] = Math.max(0, Math.round(Number(t))); set(Object.keys(r).length ? clone(r) : undefined); };
        body = h("div", { class: "row" }, textInput(r.minimum, t => upd("minimum", t), { type: "number", placeholder: "At least" }), "to", textInput(r.maximum, t => upd("maximum", t), { type: "number", placeholder: "At most" }));
      } else {
        const q = isObj(v) && "query" in v ? clone(v) : { query: "" };
        const upd = (k, nv) => { if (nv === undefined || nv === "" || (Array.isArray(nv) && !nv.length)) delete q[k]; else q[k] = nv; set(clone(q)); };
        body = h("div", { class: "stack" },
          textArea(q.query, t => upd("query", t), { placeholder: "SELECT COUNT(*) AS n FROM stage.Orders WHERE batch_id = ?", rows: 2 }),
          h("div", { class: "help" }, "One row with one whole number. Runs on the target's connection unless you choose one."),
          paramList(q.params, p => upd("params", p), doc),
          h("div", { class: "row" }, h("span", { class: "help" }, "Connection"), selectInput(q.connection, connectionNames(doc), c => upd("connection", c || undefined), { blank: "Target's connection" })));
      }
      fill(box, segmented([["number", "Number"], ["param", "Parameter"], ["range", "Range"], ["query", "Query"]], m, nm => {
        const init = nm === "number" ? 0 : nm === "param" ? (parameterNames(doc)[0] ? { param: parameterNames(doc)[0] } : undefined) : nm === "range" ? { minimum: 0 } : { query: "" };
        set(init); draw(nm, init);
      }), body);
    };
    draw(mode, value);
    return box;
  }

  // One setting of a check or a model.
  function fieldControl(meta, value, set, ctx) {
    const doc = state.doc;
    switch (meta.widget) {
      case "bool": return toggleInput(value === undefined ? meta.default : value, v => set(v), value === undefined ? "" : (value ? "Yes" : "No"));
      case "select": return selectInput(value === undefined ? meta.default : value, meta.options, v => set(v));
      case "number": return textInput(value, v => set(v === "" ? undefined : Number(v)), { type: "number", placeholder: meta.default !== null && meta.default !== undefined ? `Default ${meta.default}` : "" });
      case "scalar": return textInput(show(value), v => set(v === "" ? undefined : typed(v)), { placeholder: meta.example ? String(meta.example).replace(/^\w+: /, "") : "" });
      case "names": return chipsInput(asList(value), v => set(v.length ? v : undefined), { placeholder: meta.name === "columns" ? "Column, pattern or *" : "Column name" });
      case "scalars": return chipsInput(asList(value), v => set(v.length ? v : undefined), { placeholder: "Value, then Enter", typedValues: true });
      case "multi": {
        const chosen = new Set(asList(value));
        return h("div", { class: "pills" }, meta.options.map(o => {
          const input = h("input", { type: "checkbox" });
          input.checked = chosen.has(o);
          const label = h("label", { class: chosen.has(o) ? "on" : "" }, input, o);
          input.addEventListener("change", () => {
            input.checked ? chosen.add(o) : chosen.delete(o);
            label.classList.toggle("on", input.checked);
            set(chosen.size ? meta.options.filter(x => chosen.has(x)) : undefined);
          });
          return label;
        }));
      }
      case "sql": return textArea(value, v => set(v === "" ? undefined : v), { placeholder: meta.name === "where" ? "batch_id = ?" : "SELECT ...", rows: meta.name === "where" ? 1 : 4 });
      case "code": return textInput(value, v => set(v === "" ? undefined : v), { mono: true, placeholder: String(meta.example || "") });
      case "params": return paramList(value, v => set(v.length ? v : undefined), doc);
      case "inputs": return inputsEditor(value, v => set(v), ctx.check, doc);
      case "match": return matchEditor(value, v => set(v), ctx.check);
      case "expected": return expectedEditor(value, v => set(v), doc);
      case "yaml": return yamlBox(value, v => set(v), "column: {type: int}");
      case "alias": {
        const def = meta.default === "target" && ctx.check && ctx.check.role === "table" ? (doc.target ? "target" : "source") : meta.default;
        return selectInput(value, tableAliases(doc), v => set(v || undefined), { blank: `Default: ${def}` });
      }
      case "connection": return selectInput(value, connectionNames(doc), v => set(v || undefined), { blank: "Default: database" });
      default: return textInput(value, v => set(v === "" ? undefined : v), { placeholder: meta.example ? String(meta.example).replace(/^\w+: /, "") : "" });
    }
  }

  const WIDE = new Set(["sql", "inputs", "match", "params", "expected", "yaml", "multi", "names", "scalars"]);

  function fieldBlock(meta, value, set, ctx, removable) {
    const req = meta.required === true ? h("span", { class: "req", title: "Required" }, "*")
      : meta.required === "file" ? h("span", { class: "req", title: "Required unless the file has a key" }, "*") : null;
    const help = meta.help || MODEL_HELP[meta.name] || "";
    const example = meta.example && !String(meta.example).includes(":") ? meta.example : "";
    return h("div", { class: "field" + (WIDE.has(meta.widget) ? " wide" : ""), dataset: { field: meta.name } },
      h("div", { class: "label" }, nice(meta.name), req, h("span", { class: "name" }, meta.name),
        removable ? h("button", { type: "button", class: "btn icon ghost remove", title: `Remove ${meta.name}`, "aria-label": `Remove ${meta.name}`, onclick: () => { set(undefined); changed("form-structure"); } }, icon("x")) : null),
      fieldControl(meta, value, set, ctx),
      help ? h("div", { class: "help" }, help + (example ? ` · e.g. ${example}` : "")) : null);
  }
  const nice = name => ({ max_findings: "Accept findings", max_percent: "Accept percent", allow_empty: "Allow no rows", ignore_target_only: "Ignore target-only rows", allow_extra: "Allow extra columns",
    where: "Filter rows", params: "Filter values", inputs: "Separate filters", match: "Matching rules", utc_offset: "UTC offset", max_age_hours: "Max age (hours)",
    open_end: "Open end", inclusive_end: "Inclusive end", current_value: "Current value", expired_value: "Expired value", tolerance_percent: "Tolerance %",
    login_timeout: "Login timeout", query_timeout: "Query timeout", password_env: "Password variable", trust_server_certificate: "Trust certificate",
    poll_interval: "Poll interval", project_parameters: "Project parameters", use_32bit: "32-bit", sample_limit: "Findings kept", fetch_size: "Fetch size", work_directory: "Work folder",
  }[name] || name.charAt(0).toUpperCase() + name.slice(1).replace(/_/g, " "));

  // A set of settings: present ones with remove buttons, absent ones as add chips.
  function settingsGroup(obj, metas, ctx, { always = [], adderLabel = "Add a setting", omit = [] } = {}) {
    const present = [], absent = [];
    for (const meta of metas) {
      if (omit.includes(meta.name)) continue;
      const isAlways = always.includes(meta.name) || meta.required === true || (meta.required === "file" && !asList(state.doc.key).length);
      if (meta.name in obj || isAlways) present.push([meta, !isAlways]);
      else if (meta.name === "params" && !("where" in obj)) continue;
      else absent.push(meta);
    }
    const set = name => v => {
      if (v === undefined) delete obj[name]; else obj[name] = v;
      ctx.onChange();
    };
    const fields = h("div", { class: "fields" }, present.map(([meta, removable]) => fieldBlock(meta, obj[meta.name], set(meta.name), ctx, removable)));
    const adders = absent.length ? h("div", { class: "adders" }, h("span", { class: "label" }, adderLabel),
      absent.map(meta => h("button", { type: "button", class: "adder", title: meta.help || MODEL_HELP[meta.name] || "", onclick: () => {
        obj[meta.name] = initialValue(meta, ctx);
        ctx.onChange();
        changed("form-structure");
        requestAnimationFrame(() => { const el = document.querySelector(`[data-field="${meta.name}"] .input, [data-field="${meta.name}"] input, [data-field="${meta.name}"] textarea`); if (el) el.focus(); });
      } }, h("b", {}, "+"), nice(meta.name)))) : null;
    return [fields, adders];
  }

  function initialValue(meta, ctx) {
    switch (meta.widget) {
      case "bool": return meta.default === true ? false : true;
      case "select": return meta.default !== null && meta.default !== undefined ? meta.options.find(o => o !== meta.default) ?? meta.default : meta.options[0];
      case "number": return meta.default ?? 0;
      case "names": return meta.name === "columns" ? ["*"] : [];
      case "params": return [""];
      case "inputs": return {};
      case "match": return { column: {} };
      case "expected": return 0;
      case "alias": return meta.default === "target" && ctx && ctx.check && ctx.check.role === "table" && !state.doc.target ? "source" : meta.default || "target";
      case "connection": return "database";
      case "sql": case "code": case "text": case "scalar": return "";
      default: return meta.default ?? "";
    }
  }

  /* ---------- Builder view ---------- */

  const views = {};
  let editor;

  function tableField(label, value, set, help, opts = {}) {
    const mode = isObj(value) ? "other" : typeof value === "string" && value.startsWith("snapshot:") ? "snapshot" : "table";
    const box = h("div", { class: "field table-field" + (opts.wide ? " wide" : "") });
    const draw = (m, v) => {
      let body;
      if (m === "table") body = textInput(typeof v === "string" ? v : "", t => set(t || undefined), { placeholder: "schema.table, such as stage.Customer", mono: true });
      else if (m === "snapshot") body = textInput(typeof v === "string" ? v.replace(/^snapshot:/, "") : "", t => set(t ? "snapshot:" + t : undefined), { placeholder: "before.snap", mono: true });
      else {
        const o = isObj(v) ? v : {};
        const upd = (k, t) => { if (t === "" || t === undefined) delete o[k]; else o[k] = t; set(clone(o)); };
        body = h("div", { class: "row" },
          selectInput(o.connection, connectionNames(state.doc), c => upd("connection", c), { blank: "Connection" }),
          textInput(o.schema, t => upd("schema", t), { placeholder: "schema", mono: true }),
          textInput(o.name, t => upd("name", t), { placeholder: "table", mono: true }));
      }
      fill(box, 
        h("div", { class: "label" }, label, opts.remove ? h("button", { type: "button", class: "btn icon ghost remove", title: `Remove ${label}`, onclick: opts.remove }, icon("x")) : null),
        segmented([["table", "Table"], ["snapshot", "Snapshot file"], ["other", "On another connection"]], m, nm => {
          const nv = nm === "table" ? (typeof v === "string" && !v.startsWith("snapshot:") ? v : "") : nm === "snapshot" ? "snapshot:" : { connection: connectionNames(state.doc)[1] || "database", schema: "dbo", name: "" };
          set(nv === "" ? undefined : nv); draw(nm, nv);
          if (nm === "other" || nm === "snapshot") changed("form");
        }),
        body,
        h("div", { class: "help" }, m === "snapshot" ? "Rows saved earlier with etl-verify snapshot --data. Take it before the load." : help));
    };
    draw(mode, value);
    return box;
  }

  function suiteCard() {
    const doc = state.doc;
    const set = key => v => { if (v === undefined || v === "" || (Array.isArray(v) && !v.length)) delete doc[key]; else doc[key] = v; changed("form"); };
    const basics = h("div", { class: "fields" },
      h("div", { class: "field" }, h("label", {}, "Name ", h("span", { class: "req" }, "*")), textInput(doc.name, set("name"), { placeholder: "Customer load" }), h("div", { class: "help" }, DATA.suiteHelp.name)),
      h("div", { class: "field" }, h("label", {}, "Server ", h("span", { class: "req" }, "*")), textInput(doc.server, set("server"), { placeholder: "SQLHOST", mono: true }), h("div", { class: "help" }, DATA.suiteHelp.server)),
      h("div", { class: "field" }, h("label", {}, "Database ", h("span", { class: "req" }, "*")), textInput(doc.database, set("database"), { placeholder: "Warehouse", mono: true }), h("div", { class: "help" }, DATA.suiteHelp.database)),
      tableField("Source table", doc.source, set("source"), DATA.suiteHelp.source),
      tableField("Target table", doc.target, set("target"), DATA.suiteHelp.target),
      h("div", { class: "field" }, h("label", {}, "Key"), chipsInput(asList(doc.key), v => set("key")(v.length === 1 ? v[0] : v.length ? v : undefined), { placeholder: "customer_id" }), h("div", { class: "help" }, DATA.suiteHelp.key)),
      h("div", { class: "field wide" }, h("label", {}, "Leave out everywhere"), chipsInput(asList(doc.exclude), v => set("exclude")(v), { placeholder: "loaded_at, audit_*" }), h("div", { class: "help" }, DATA.suiteHelp.exclude)));
    return h("section", { class: "card glass" },
      h("div", { class: "card-head" }, h("span", { class: "step" }, "1"), h("div", {}, h("h2", {}, "What to test"), h("p", {}, "The server, the tables and the key that identifies a row."))),
      basics,
      parametersBlock(), tablesBlock(), connectionsBlock(), jobsBlock(), advancedBlock());
  }

  function more(title, note, count, body, open) {
    const d = h("details", { class: "more", open: open || undefined }, h("summary", {}, icon("chev"), title, count ? h("span", { class: "badge accent" }, count) : null, note ? h("small", {}, " · " + note) : null), h("div", { class: "more-body" }, body));
    d.querySelector("summary svg").classList.add("chev");
    const key = "more:" + title;
    if (state.collapsed.has(key)) d.open = true;
    d.addEventListener("toggle", () => { d.open ? state.collapsed.add(key) : state.collapsed.delete(key); });
    return d;
  }

  function mapRows(obj, render, addLabel, onAdd) {
    return h("div", { class: "stack" }, Object.keys(obj).map(render), button(addLabel, { cls: "sm", icon: "plus", onclick: onAdd }));
  }

  function renameKey(obj, from, to) {
    const entries = Object.entries(obj).map(([k, v]) => [k === from ? to : k, v]);
    for (const k of Object.keys(obj)) delete obj[k];
    for (const [k, v] of entries) obj[k] = v;
  }

  function parametersBlock() {
    const doc = state.doc;
    const params = isObj(doc.parameters) ? doc.parameters : {};
    const commit = () => { if (Object.keys(params).length) doc.parameters = params; else delete doc.parameters; changed("form"); };
    const body = h("div", { class: "stack" }, h("div", { class: "help" }, DATA.suiteHelp.parameters),
      mapRows(params, name => {
        const key = textInput(name, t => { if (!t || (t !== name && t in params)) { key.classList.add("invalid"); return; } key.classList.remove("invalid"); renameKey(params, name, t); name = t; commit(); }, { placeholder: "batch", mono: true });
        return h("div", { class: "row" }, key, textInput(show(params[name]), t => { params[name] = t === "" ? null : typed(t); commit(); }, { placeholder: "Value. Leave empty to give it with --param", mono: true }),
          button("", { cls: "icon ghost", icon: "x", title: `Remove parameter ${name}`, onclick: () => { delete params[name]; commit(); changed("form-structure"); } }));
      }, "Add a parameter", () => { let k = "batch", n = 2; while (k in params) k = `param${n++}`; params[k] = null; commit(); changed("form-structure"); }));
    return more("Parameters", "values that change each run", Object.keys(params).length, body);
  }

  function tablesBlock() {
    const doc = state.doc;
    const tables = isObj(doc.tables) ? doc.tables : {};
    const commit = () => { if (Object.keys(tables).length) doc.tables = tables; else delete doc.tables; changed("form"); };
    const body = h("div", { class: "stack" }, h("div", { class: "help" }, DATA.suiteHelp.tables + ". Checks pick them with source, target or table."),
      ...Object.keys(tables).map(alias => {
        const name = textInput(alias, t => { if (!t || (t !== alias && (t in tables || t === "source" || t === "target"))) { name.classList.add("invalid"); return; } name.classList.remove("invalid"); renameKey(tables, alias, t); alias = t; commit(); }, { placeholder: "orders", mono: true });
        return h("div", { class: "sub" }, h("div", { class: "row", style: { marginBottom: "8px" } }, h("span", { class: "help" }, "Short name"), name),
          tableField("Table", tables[alias], v => { if (v === undefined) tables[alias] = ""; else tables[alias] = v; commit(); }, "A table, a snapshot file, or a table on another connection", { remove: () => { delete tables[alias]; commit(); changed("form-structure"); } }));
      }),
      button("Add a table", { cls: "sm", icon: "plus", onclick: () => { let k = "before", n = 2; while (k in tables) k = `table${n++}`; tables[k] = ""; commit(); changed("form-structure"); } }));
    return more("More tables", "snapshots, lookups, a second source", Object.keys(tables).length, body);
  }

  function connectionsBlock() {
    const doc = state.doc;
    const conns = isObj(doc.connections) ? doc.connections : {};
    const own = isObj(doc.connection) ? doc.connection : {};
    const commit = () => {
      if (Object.keys(conns).length) doc.connections = conns; else delete doc.connections;
      if (Object.keys(own).length) doc.connection = own; else delete doc.connection;
      changed("form");
    };
    const ctx = { onChange: commit };
    const body = h("div", { class: "stack" },
      h("div", { class: "sub" }, h("div", { class: "sub-head" }, "Sign-in for this file's server"), ...settingsGroup(own, DATA.connectionFields, ctx, { adderLabel: "Add a connection setting" })),
      h("div", { class: "help" }, DATA.suiteHelp.connections + ". Use them in tables, Custom SQL and Check connection."),
      ...Object.keys(conns).map(alias => {
        const c = conns[alias] = isObj(conns[alias]) ? conns[alias] : {};
        const name = textInput(alias, t => { if (!t || t === "database" || (t !== alias && t in conns)) { name.classList.add("invalid"); return; } name.classList.remove("invalid"); renameKey(conns, alias, t); alias = t; commit(); }, { placeholder: "stage_db", mono: true });
        const upd = k => t => { if (t === "") delete c[k]; else c[k] = t; commit(); };
        return h("div", { class: "sub" },
          h("div", { class: "row", style: { marginBottom: "8px" } }, name, button("", { cls: "icon ghost", icon: "x", title: `Remove connection ${alias}`, onclick: () => { delete conns[alias]; commit(); changed("form-structure"); } })),
          h("div", { class: "fields" },
            h("div", { class: "field" }, h("label", {}, "Server ", h("span", { class: "req" }, "*")), textInput(c.server, upd("server"), { placeholder: "SQL-STAGE", mono: true })),
            h("div", { class: "field" }, h("label", {}, "Database ", h("span", { class: "req" }, "*")), textInput(c.database, upd("database"), { placeholder: "Landing", mono: true }))),
          ...settingsGroup(c, DATA.connectionFields, ctx, { adderLabel: "More settings" }));
      }),
      button("Add a connection", { cls: "sm", icon: "plus", onclick: () => { let k = "stage_db", n = 2; while (k in conns) k = `db${n++}`; conns[k] = { server: "", database: "" }; commit(); changed("form-structure"); } }));
    return more("Connections and sign-in", "other servers, SQL logins, encryption", Object.keys(conns).length + Object.keys(own).length, body);
  }

  function jobsBlock() {
    const doc = state.doc;
    const jobs = Array.isArray(doc.jobs) ? doc.jobs : [];
    const commit = () => { if (jobs.length) doc.jobs = jobs; else delete doc.jobs; changed("form"); };
    const ctx = { onChange: commit };
    const body = h("div", { class: "stack" },
      h("div", { class: "notice warn" }, "Jobs and packages change data. etl-verify starts them only with --start-jobs, in this order, before the checks."),
      ...jobs.map((job, i) => {
        const isPackage = isObj(job) && "folder" in job;
        const metas = isPackage ? DATA.packageFields : DATA.jobFields;
        return h("div", { class: "sub" },
          h("div", { class: "sub-head" }, h("span", { class: "badge accent" }, isPackage ? "SSIS package" : "SQL Agent job"), `Step ${i + 1}`, h("span", { class: "spacer" }),
            h("span", { class: "help" }, "Connection"), selectInput(job.connection, connectionNames(doc), v => { if (v) job.connection = v; else delete job.connection; commit(); }, { blank: "database" }),
            button("", { cls: "icon ghost", icon: "x", title: "Remove this step", onclick: () => { jobs.splice(i, 1); commit(); changed("form-structure"); } })),
          ...settingsGroup(job, metas, ctx, { adderLabel: "More settings" }));
      }),
      h("div", { class: "row" },
        button("Add an Agent job", { cls: "sm", icon: "plus", onclick: () => { jobs.push({ name: "" }); commit(); changed("form-structure"); } }),
        button("Add an SSIS package", { cls: "sm", icon: "plus", onclick: () => { jobs.push({ folder: "", project: "", package: "" }); commit(); changed("form-structure"); } })));
    return more("Jobs and packages", "start a load before the checks", jobs.length, body);
  }

  function advancedBlock() {
    const doc = state.doc;
    const report = isObj(doc.report) ? doc.report : {};
    const settings = isObj(doc.settings) ? doc.settings : {};
    const commit = () => {
      if (Object.keys(report).length) doc.report = report; else delete doc.report;
      if (Object.keys(settings).length) doc.settings = settings; else delete doc.settings;
      changed("form");
    };
    const ctx = { onChange: commit };
    const body = h("div", { class: "stack" },
      h("div", { class: "sub" }, h("div", { class: "sub-head" }, "Report"), ...settingsGroup(report, DATA.reportFields, ctx)),
      h("div", { class: "sub" }, h("div", { class: "sub-head" }, "Run"), ...settingsGroup(settings, DATA.settingsFields, ctx)),
      h("div", { class: "sub" }, h("div", { class: "sub-head" }, "Your own rules (templates)"), h("div", { class: "help", style: { marginBottom: "6px" } }, DATA.suiteHelp.templates + ". Each needs a kind. {{column}} and {{target}} are filled in when used."),
        yamlBox(doc.templates, v => { if (v === undefined) delete doc.templates; else doc.templates = v; changed("form"); }, "no_blank_text:\n  kind: custom_sql\n  connection: database\n  query: SELECT {{key}} FROM {{target}} WHERE ...")),
      h("div", { class: "sub" }, h("div", { class: "sub-head" }, "Shared files"), h("div", { class: "help", style: { marginBottom: "6px" } }, DATA.suiteHelp.include),
        chipsInput(asList(doc.include), v => { if (v.length) doc.include = v; else delete doc.include; changed("form"); }, { placeholder: "shared.yaml" })));
    const count = Object.keys(report).length + Object.keys(settings).length + (doc.templates ? 1 : 0) + (doc.include ? 1 : 0);
    return more("Report, run settings and your own rules", null, count, body);
  }

  function testCard(entry, i, total, issues) {
    const doc = state.doc;
    const name = entryName(entry);
    const check = name ? findCheck(name) : null;
    const opts = clone(entryOptions(entry));
    const commit = () => { doc.tests[i] = makeEntry(check ? check.label : name, opts); changed("form"); };
    const ctx = { onChange: commit, check };
    const group = check ? check.group : "other";
    const mine = issues.filter(p => p.test === i);
    const dot = h("span", { class: "status-dot" + (mine.some(p => p.sev === "err") ? " err" : mine.some(p => p.sev === "warn") ? " warn" : ""), title: mine.length ? mine.map(p => p.text).join("\n") : "Ready" });
    const title = h("input", { class: "input title", placeholder: check ? check.label : name || "Check", "aria-label": "Title shown in the report" });
    title.value = opts.title || "";
    title.addEventListener("input", () => { if (title.value) opts.title = title.value; else delete opts.title; commit(); });
    const key = `test:${i}`;
    const collapsed = state.collapsed.has(key);
    const card = h("article", { class: "test glass" + (collapsed ? " collapsed" : "") + (opts.enabled === false ? " disabled" : "") + (state.fresh === i ? " enter" : ""), id: `test-${i}`, style: { "--g": GROUP_COLOR[group] } },
      h("div", { class: "test-head" },
        h("span", { class: "num" }, String(i + 1).padStart(2, "0")), dot,
        h("span", { class: "kind", title: check ? check.question : "Your own rule" }, check ? check.label : name || "?"),
        title,
        h("div", { class: "actions" },
          check ? toggleInput(opts.enabled !== false, v => { if (v) delete opts.enabled; else opts.enabled = false; commit(); card.classList.toggle("disabled", !v); }, "") : null,
          button("", { cls: "icon ghost", icon: "up", title: "Move up", disabled: i === 0, onclick: () => moveTest(i, -1) }),
          button("", { cls: "icon ghost", icon: "down", title: "Move down", disabled: i === total - 1, onclick: () => moveTest(i, 1) }),
          button("", { cls: "icon ghost", icon: "dup", title: "Duplicate", onclick: () => { doc.tests.splice(i + 1, 0, clone(doc.tests[i])); state.fresh = i + 1; changed("form-structure"); } }),
          button("", { cls: "icon ghost", icon: "collapse", title: collapsed ? "Expand" : "Collapse", onclick: () => { collapsed ? state.collapsed.delete(key) : state.collapsed.add(key); card.classList.toggle("collapsed"); } }),
          button("", { cls: "icon ghost danger", icon: "trash", title: "Remove", onclick: () => { doc.tests.splice(i, 1); changed("form-structure"); toast("Check removed. Undo brings it back."); } }))));
    const body = h("div", { class: "test-body" });
    if (check) {
      body.append(h("p", { class: "question" }, check.question + " ", h("a", { href: "#", onclick: e => { e.preventDefault(); openCheck(check.label); } }, "Details")));
      const main = check.fields.filter(f => !f.common);
      const common = check.fields.filter(f => f.common && f.name !== "title" && f.name !== "enabled");
      const [mainFields, mainAdders] = settingsGroup(opts, main, ctx, { adderLabel: "Add a setting" });
      const [commonFields, commonAdders] = settingsGroup(opts, common, ctx, { adderLabel: "Filters and how findings count" });
      body.append(mainFields, commonFields, mainAdders || h("span"), commonAdders || h("span"));
    } else if (name && customRules(doc)[name]) {
      body.append(h("p", { class: "question" }, "Your own rule from Report, run settings and your own rules. Give the values it needs."),
        yamlBox(Object.keys(opts).length ? opts : undefined, v => { Object.keys(opts).forEach(k => delete opts[k]); Object.assign(opts, isObj(v) ? v : {}); commit(); }, "title: Name is not blank\ncolumn: customer_name"));
    } else {
      body.append(h("div", { class: "notice warn" }, `'${name}' is not a check. Edit it in the editor, or remove it.`));
    }
    card.append(body);
    return card;
  }

  function moveTest(i, step) {
    const tests = state.doc.tests;
    const [item] = tests.splice(i, 1);
    tests.splice(i + step, 0, item);
    state.fresh = i + step;
    changed("form-structure");
  }

  function addTest(label, options) {
    if (!isChecklist(state.doc)) { toast("Start a checklist first"); return; }
    if (!Array.isArray(state.doc.tests)) state.doc.tests = [];
    state.doc.tests.push(options ? makeEntry(label, options) : label);
    state.fresh = state.doc.tests.length - 1;
    switchView("builder");
    changed("form-structure");
    requestAnimationFrame(() => {
      const el = document.getElementById(`test-${state.fresh}`);
      if (el) el.scrollIntoView({ behavior: "smooth", block: "center" });
    });
    toast(`Added ${label}`);
  }

  function palette() {
    const search = h("input", { class: "input", placeholder: "Search checks, such as duplicates, SCD2 or counts", "aria-label": "Search checks" });
    const list = h("div");
    const draw = () => {
      const q = search.value.trim().toLowerCase();
      fill(list, ...DATA.groups.map(g => {
        const items = DATA.checks.filter(c => c.group === g.id && (!q || (c.label + " " + c.question + " " + c.kind + " " + g.title).toLowerCase().includes(q)));
        if (!items.length) return null;
        return h("div", { class: "palette-group" }, h("h4", {}, g.title), h("div", { class: "palette-grid" }, items.map(c =>
          h("button", { type: "button", class: "palette-item", style: { "--g": GROUP_COLOR[c.group] }, onclick: () => { close(); addTest(c.label); } }, h("strong", {}, c.label), h("span", {}, c.question)))));
      }).filter(Boolean));
      const rules = Object.keys(customRules(state.doc)).filter(r => !q || r.toLowerCase().includes(q));
      if (rules.length) list.append(h("div", { class: "palette-group" }, h("h4", {}, "Your own rules"), h("div", { class: "palette-grid" }, rules.map(r =>
        h("button", { type: "button", class: "palette-item", style: { "--g": "var(--g-other)" }, onclick: () => { close(); addTest(r, { title: r }); } }, h("strong", {}, r), h("span", {}, "From this file's templates"))))));
      if (!list.children.length) list.append(h("p", { class: "hint" }, "No check matches. Custom SQL covers any rule a SELECT can express."));
    };
    search.addEventListener("input", draw);
    search.addEventListener("keydown", e => { if (e.key === "Enter") { const first = list.querySelector(".palette-item"); if (first) first.click(); } });
    const close = modal(h("div", {}, h("h2", {}, "Add a check"), h("p", { class: "hint", style: { marginTop: 0 } }, "Pick what you want to prove. You can change every setting afterwards."), search, list));
    draw();
    search.focus();
  }

  function modal(content) {
    const overlay = h("div", { class: "overlay", role: "dialog", "aria-modal": "true" }, h("div", { class: "modal glass" }, content));
    const close = () => { overlay.remove(); document.removeEventListener("keydown", esc); };
    const esc = e => { if (e.key === "Escape") close(); };
    overlay.addEventListener("mousedown", e => { if (e.target === overlay) close(); });
    document.addEventListener("keydown", esc);
    document.body.append(overlay);
    return close;
  }

  function formColumn() {
    const doc = state.doc;
    const col = views.builder.form;
    const scrollY = window.scrollY;
    const fileInput = h("input", { type: "file", accept: ".yaml,.yml,.json", hidden: true, onchange: e => openFile(e.target.files[0]) });
    const toolbar = h("div", { class: "toolbar" },
      button("New file", { icon: "file", onclick: newFile }),
      button("Open file", { icon: "open", onclick: () => fileInput.click() }), fileInput,
      button("Start from a template", { icon: "wand", onclick: () => switchView("templates") }),
      h("span", { class: "spacer" }),
      views.builder.undo = button("", { cls: "icon", icon: "undo", title: "Undo (Ctrl+Z)", onclick: undo, disabled: !state.past.length }),
      views.builder.redo = button("", { cls: "icon", icon: "redo", title: "Redo (Ctrl+Y)", onclick: redo, disabled: !state.future.length }));
    if (!isChecklist(doc)) {
      const kind = isObj(doc) && "generate" in doc ? "a test data plan" : isObj(doc) && "version" in doc ? "a full suite (version: 1)" : "not a checklist";
      fill(col, toolbar, h("section", { class: "card glass" }, h("div", { class: "notice" },
        h("div", {}, h("strong", {}, `This file is ${kind}.`), h("p", { style: { margin: "4px 0 0" } }, "The form builds checklist files, which most tests use. Edit this file as text in the editor, then copy or download it. New file starts a checklist."))),
        h("div", { class: "row", style: { marginTop: "12px" } }, button("New checklist", { cls: "primary", icon: "plus", onclick: newFile }))));
      return;
    }
    const issues = problems(doc);
    const tests = Array.isArray(doc.tests) ? doc.tests : [];
    const testsHead = h("div", { class: "tests-head" }, h("span", { class: "step" }, "2"), h("h2", {}, "Checks"), h("span", { class: "badge" }, String(tests.length)), h("span", { class: "spacer" }),
      tests.length > 1 ? button("Collapse all", { cls: "sm ghost", onclick: () => { tests.forEach((_, i) => state.collapsed.add(`test:${i}`)); changed("form-structure"); } }) : null,
      tests.length > 1 ? button("Expand all", { cls: "sm ghost", onclick: () => { tests.forEach((_, i) => state.collapsed.delete(`test:${i}`)); changed("form-structure"); } }) : null,
      button("Add a check", { cls: "primary", icon: "plus", onclick: palette }));
    const cards = tests.length ? tests.map((t, i) => testCard(t, i, tests.length, issues)) : [h("div", { class: "empty glass" },
      h("h3", {}, "No checks yet"), h("p", { style: { margin: 0 } }, "Add the checks that prove the load is right, or start from a ready set."),
      h("div", { class: "row" }, button("Add a check", { cls: "primary", icon: "plus", onclick: palette }),
        ["Compare row counts", "Compare rows", "No duplicates", "Change counts"].map(l => button(l, { cls: "sm", onclick: () => addTest(l) }))))];
    fill(col, toolbar, suiteCard(), testsHead, ...cards,
      tests.length ? h("div", { class: "row", style: { justifyContent: "center", margin: "6px 0 30px" } }, button("Add another check", { icon: "plus", onclick: palette })) : null);
    state.fresh = null;
    window.scrollTo({ top: scrollY });
  }

  function editorColumn() {
    const col = views.builder.side;
    editor = new CodeEditor({ lang: state.format, onInput: text => fromEditor(text) });
    const fileName = h("input", { class: "input file", "aria-label": "File name", value: state.file });
    fileName.addEventListener("input", () => { state.file = fileName.value.trim() || "checks.yaml"; save(); renderCommands(); });
    views.builder.fileName = fileName;
    const formatSeg = h("span");
    const drawFormat = () => fill(formatSeg, segmented([["yaml", "YAML"], ["json", "JSON"]], state.format, f => {
      if (state.editorError) { toast("Fix the error in the editor first"); return; }
      state.format = f;
      state.file = state.file.replace(/\.(ya?ml|json)$/i, "") + (f === "json" ? ".json" : ".yaml");
      fileName.value = state.file;
      drawFormat();
      syncEditor(true);
      renderCommands();
      save();
    }));
    drawFormat();
    const status = h("div", { class: "status" });
    views.builder.status = status;
    const card = h("section", { class: "card glass editor-card" },
      h("div", { class: "editor-top" }, formatSeg, fileName,
        button("Copy", { cls: "sm", icon: "copy", onclick: () => copyText(editor.value, "File copied") }),
        button("Download", { cls: "sm primary", icon: "download", onclick: downloadFile })),
      editor.el, status);
    const problemsBox = h("div");
    const commandsBox = h("div");
    views.builder.problems = problemsBox;
    views.builder.commands = commandsBox;
    let tab = "problems";
    const tabs = h("div", { class: "panel-tabs" });
    const drawTabs = () => {
      const issues = problems(state.doc);
      const errs = issues.filter(p => p.sev === "err").length;
      fill(tabs, segmented([["problems", `Problems${errs ? ` (${errs})` : ""}`], ["commands", "Run it"]], tab, t => { tab = t; drawTabs(); }));
      problemsBox.hidden = tab !== "problems";
      commandsBox.hidden = tab !== "commands";
    };
    views.builder.drawTabs = drawTabs;
    fill(col, card, h("section", { class: "card glass side-card" }, tabs, problemsBox, commandsBox));
    drawTabs();
  }

  function syncEditor(force) {
    if (!editor) return;
    if (!force && document.activeElement === editor.area) return;
    state.editorError = null;
    editor.lang = state.format;
    editor.markError(null);
    editor.setValue(serialize());
    renderStatus();
  }

  function fromEditor(text) {
    let doc;
    try {
      doc = state.format === "json" ? JSON.parse(text) : Y.parse(text);
      if (!isObj(doc)) throw new Error("The file must be a mapping, such as name: ... on the first line");
    } catch (e) {
      const line = e.line || (/line (\d+)/i.exec(e.message) || /position (\d+)/.exec(e.message) ? lineOfJsonError(text, e) : null);
      state.editorError = e.message;
      editor.markError(line);
      renderStatus();
      return;
    }
    state.editorError = null;
    editor.markError(null);
    state.doc = doc;
    changed("editor");
  }
  function lineOfJsonError(text, e) {
    const m = /position (\d+)/.exec(e.message);
    if (m) return text.slice(0, Number(m[1])).split("\n").length;
    const l = /line (\d+)/i.exec(e.message);
    return l ? Number(l[1]) : null;
  }

  function renderStatus() {
    const s = views.builder.status;
    if (!s) return;
    const lines = editor.value.split("\n").length - 1;
    if (state.editorError) {
      s.className = "status bad";
      fill(s, h("span", { class: "dot" }), state.editorError, h("span", { class: "spacer" }), "The form shows the last valid version");
    } else {
      s.className = "status";
      const n = Array.isArray(state.doc.tests) ? state.doc.tests.length : 0;
      fill(s, h("span", { class: "dot" }), "In sync with the form", h("span", { class: "spacer" }), `${n} check${n === 1 ? "" : "s"} · ${lines} lines · saved in this browser`);
    }
  }

  function renderProblems() {
    const box = views.builder.problems;
    if (!box) return;
    const issues = problems(state.doc);
    const sevLabel = { err: ["Error", "err"], warn: ["Note", "warn"], info: ["Info", "accent"] };
    fill(box, h("ul", { class: "problems" }, issues.length ? issues.map(p => h("li", {
      onclick: () => { if (p.test !== undefined) { const el = document.getElementById(`test-${p.test}`); if (el) { el.scrollIntoView({ behavior: "smooth", block: "center" }); el.classList.remove("flash"); void el.offsetWidth; el.classList.add("flash"); } } else window.scrollTo({ top: 0, behavior: "smooth" }); },
    }, h("span", { class: "badge sev " + sevLabel[p.sev][1] }, sevLabel[p.sev][0]), p.text)) : h("li", { class: "none" }, h("span", { class: "badge ok sev" }, "Ready"),
      isChecklist(state.doc) ? "No problems found. Run etl-verify validate to check it against the tool itself." : "The form does not check this kind of file. Run etl-verify validate.")));
    if (views.builder.drawTabs) views.builder.drawTabs();
  }

  function renderCommands() {
    const box = views.builder.commands;
    if (!box) return;
    const doc = state.doc, file = state.file || "checks.yaml";
    const quote = f => (/\s/.test(f) ? `"${f}"` : f);
    const cmd = (text, note, warn) => [note ? h("p", { class: "cmd-note" + (warn ? " warn" : "") }, note) : null,
      h("div", { class: "cmd" }, h("code", {}, text), button("", { cls: "icon sm", icon: "copy", title: "Copy command", onclick: () => copyText(text, "Command copied") }))];
    const items = [];
    if (isObj(doc) && "generate" in doc) {
      items.push(cmd(`etl-verify data validate ${quote(file)}`, "Check the plan, then create rows as CSV:"), cmd(`etl-verify data generate ${quote(file)} rows.csv`));
    } else {
      items.push(cmd(`etl-verify validate ${quote(file)} --list`, `Save the file as ${file}, then check it. This needs no server:`));
      const snaps = [];
      const keys = asList(doc.key).join(" ");
      for (const [alias, t] of Object.entries({ source: doc.source, target: doc.target, ...(isObj(doc.tables) ? doc.tables : {}) })) {
        const file2 = typeof t === "string" && t.startsWith("snapshot:") ? t.slice(9) : isObj(t) && t.snapshot ? t.snapshot : null;
        if (!file2) continue;
        const live = typeof doc.target === "string" && !doc.target.startsWith("snapshot:") ? doc.target : "SCHEMA.TABLE";
        snaps.push(file2);
        items.push(cmd(`etl-verify snapshot --data ${live} ${file2}${keys ? " --key " + keys : ""}`, `Before the load, keep the rows for ${alias}:`));
      }
      const missing = parameterNames(doc).filter(p => doc.parameters[p] === null || doc.parameters[p] === "");
      const params = missing.map(p => ` --param ${p}=VALUE`).join("");
      if (Array.isArray(doc.jobs) && doc.jobs.length) items.push(cmd(`etl-verify run ${quote(file)} --start-jobs${params}`, "Start the jobs, then run the checks. This changes data:", true));
      else items.push(cmd(`etl-verify run ${quote(file)}${params}`, "Run the checks and open the report:"));
      if (missing.length) items.push(h("p", { class: "cmd-note" }, `Replace VALUE for ${missing.join(", ")}.`));
      if (snaps.length) items.push(cmd(`etl-verify snapshots delete ${snaps.join(" ")}`, "When you are done, delete the snapshots:"));
    }
    fill(box, ...items.flat());
  }

  function downloadFile() {
    if (state.editorError) { toast("Fix the error in the editor first"); return; }
    let name = (state.file || "checks").trim();
    if (!/\.(ya?ml|json)$/i.test(name)) name += state.format === "json" ? ".json" : ".yaml";
    download(name, editor.value);
  }

  function newFile() {
    state.doc = { name: "", server: "", database: "", tests: [] };
    state.file = "checks." + (state.format === "json" ? "json" : "yaml");
    views.builder.fileName.value = state.file;
    changed("all");
    toast("New file. Undo brings the old one back.");
  }

  function openFile(file) {
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => {
      const text = String(reader.result);
      const json = /\.json$/i.test(file.name);
      openText(text, file.name, json ? "json" : "yaml");
    };
    reader.readAsText(file);
  }

  function openText(text, name, format = "yaml") {
    let doc;
    try { doc = format === "json" ? JSON.parse(text) : Y.parse(text); }
    catch (e) {
      switchView("builder");
      state.format = format;
      editor.lang = format;
      editor.setValue(text);
      fromEditor(text);
      toast("The file has an error. It is marked in the editor");
      return;
    }
    if (!isObj(doc)) { toast("That file is not an etl-verify file"); return; }
    state.doc = doc;
    state.format = format;
    state.file = name;
    views.builder.fileName.value = name;
    switchView("builder");
    changed("all");
    window.scrollTo({ top: 0, behavior: "smooth" });
    toast(`Opened ${name}`);
  }

  // Add the tests of a fragment or checklist to the current file.
  function addTests(text) {
    let doc;
    try { doc = Y.parse(text); } catch (e) { toast(e.message); return; }
    const tests = isObj(doc) && Array.isArray(doc.tests) ? doc.tests : [];
    if (!tests.length) { toast("No tests in this example"); return; }
    if (!isChecklist(state.doc)) { toast("Start a checklist first"); return; }
    if (!Array.isArray(state.doc.tests)) state.doc.tests = [];
    const start = state.doc.tests.length;
    state.doc.tests.push(...clone(tests));
    for (const k of ["parameters", "tables", "templates"]) if (isObj(doc[k])) state.doc[k] = { ...doc[k], ...(isObj(state.doc[k]) ? state.doc[k] : {}) };
    state.fresh = start;
    switchView("builder");
    changed("all");
    requestAnimationFrame(() => { const el = document.getElementById(`test-${start}`); if (el) el.scrollIntoView({ behavior: "smooth", block: "center" }); });
    toast(`Added ${tests.length} check${tests.length === 1 ? "" : "s"}`);
  }

  // Everything that follows a change: the editor, the problems, the commands and saving.
  function changed(source, { skipHistory = false } = {}) {
    if (!skipHistory) remember(source !== "form");
    if (source === "form-structure" || source === "editor" || source === "all") formColumn();
    if (source !== "editor") syncEditor(source === "all");
    else renderStatus();
    renderProblems();
    renderCommands();
    updateHistoryButtons();
    refreshDots();
    save();
  }

  function refreshDots() {
    const issues = problems(state.doc);
    document.querySelectorAll(".test").forEach(card => {
      const i = Number(card.id.replace("test-", ""));
      const mine = issues.filter(p => p.test === i);
      const dot = card.querySelector(".status-dot");
      if (!dot) return;
      dot.className = "status-dot" + (mine.some(p => p.sev === "err") ? " err" : mine.some(p => p.sev === "warn") ? " warn" : "");
      dot.title = mine.length ? mine.map(p => p.text).join("\n") : "Ready";
    });
  }

  function updateHistoryButtons() {
    if (views.builder.undo) views.builder.undo.disabled = !state.past.length && JSON.stringify(state.doc) === lastSnapshot;
    if (views.builder.redo) views.builder.redo.disabled = !state.future.length;
  }

  function buildBuilder() {
    const form = h("div", { class: "form-col" });
    const side = h("aside", { class: "editor-col", "aria-label": "File" });
    views.builder = { el: h("section", { class: "view", dataset: { view: "builder" } }, h("div", { class: "builder-grid" }, form, side)), form, side };
    editorColumn();
    formColumn();
    syncEditor(true);
    renderProblems();
    renderCommands();
    return views.builder.el;
  }

  /* ---------- Snippet (read-only code with actions) ---------- */

  function snippet(text, lang, actions = []) {
    const ed = new CodeEditor({ readOnly: true, lang: lang === "yml" ? "yaml" : lang, value: text.replace(/\n$/, "") });
    return h("div", { class: "snippet" + (lang === "console" ? " console" : "") },
      h("div", { class: "snippet-bar" }, h("span", { class: "lang" }, lang), ...actions,
        button("Copy", { cls: "sm", icon: "copy", onclick: () => copyText(text, "Copied") })),
      ed.el);
  }

  function yamlActions(text, fileName) {
    let doc = null;
    try { doc = Y.parse(text); } catch (e) { return []; }
    const actions = [];
    if (isObj(doc) && Array.isArray(doc.tests) && !("version" in doc)) {
      if (doc.name && doc.server) actions.push(button("Open in builder", { cls: "sm", icon: "open", onclick: () => openText(text, fileName || slug(doc.name) + ".yaml") }));
      actions.push(button("Add to my file", { cls: "sm", icon: "plus", onclick: () => addTests(text) }));
    } else if (isObj(doc) && ("version" in doc || "generate" in doc)) {
      actions.push(button("Open in editor", { cls: "sm", icon: "open", onclick: () => openText(text, fileName || slug(doc.name || "suite") + ".yaml") }));
    }
    if (isObj(doc) && (doc.name || doc.version)) actions.push(button("Download", { cls: "sm", icon: "download", onclick: () => download(fileName || slug(doc.name || "suite") + ".yaml", text) }));
    return actions;
  }

  /* ---------- Templates view ---------- */

  function buildTemplates() {
    const list = h("div", { class: "side-list" });
    const docEl = h("article", { class: "doc glass" });
    const search = h("input", { class: "input search", placeholder: "Search templates", "aria-label": "Search templates" });
    let current = DATA.templates.find(t => t.file === "daily-load.yaml") || DATA.templates[0];
    const labels = new Set(DATA.checks.map(c => c.label));
    const groupOf = t => t.type === "plan" ? "Test data" : t.type === "baseline" ? "Baselines" : labels.has(t.title) ? "One check each" : "Ready scenarios";
    const draw = () => {
      const q = search.value.trim().toLowerCase();
      const groups = ["Ready scenarios", "One check each", "Test data", "Baselines"];
      fill(list, ...groups.flatMap(g => {
        const items = DATA.templates.filter(t => groupOf(t) === g && (!q || (t.title + t.question + t.text).toLowerCase().includes(q)));
        if (!items.length) return [];
        return [h("div", { class: "side-group" }, g), ...items.map(t => {
          const check = findCheck(t.title);
          return h("button", { type: "button", class: "side-item", "aria-current": String(t === current), style: check ? { "--g": GROUP_COLOR[check.group] } : {}, onclick: () => { current = t; draw(); show_(); } },
            h("strong", {}, check ? h("span", { class: "dotg" }) : null, t.title), h("span", {}, t.question));
        })];
      }));
    };
    const show_ = () => {
      const t = current;
      const lang = t.file.endsWith(".json") ? "json" : "yaml";
      const actions = [];
      if (t.type === "checklist") {
        actions.push(button("Open in builder", { cls: "primary", icon: "open", onclick: () => openText(t.text, t.file) }));
        actions.push(button("Add its checks to my file", { icon: "plus", onclick: () => addTests(t.text) }));
      } else if (t.type === "plan") actions.push(button("Open in editor", { cls: "primary", icon: "open", onclick: () => openText(t.text, t.file) }));
      actions.push(button("Copy", { icon: "copy", onclick: () => copyText(t.text, "Template copied") }), button("Download", { icon: "download", onclick: () => download(t.file, t.text) }));
      const check = findCheck(t.title);
      fill(docEl, 
        h("h1", {}, t.title), h("p", { class: "lede" }, t.question),
        t.comments.filter(c => c.trim()).length ? h("div", { class: "notice", style: { marginBottom: "12px" } }, h("div", {}, t.comments.filter(c => c.trim()).map(c => h("div", {}, c)))) : null,
        h("div", { class: "doc-actions" }, actions, check ? button("About this check", { cls: "ghost", onclick: () => openCheck(check.label) }) : null),
        snippet(t.text, lang, [h("span", { class: "badge" }, t.file)]));
      docEl.classList.remove("view"); void docEl.offsetWidth; docEl.classList.add("view");
    };
    search.addEventListener("input", draw);
    draw();
    show_();
    views.templates = { el: h("section", { class: "view", dataset: { view: "templates" }, hidden: true }, h("div", { class: "library" }, h("aside", { class: "side glass" }, search, list), docEl)) };
    return views.templates.el;
  }

  /* ---------- Checks view ---------- */

  function buildChecks() {
    const main = h("article", { class: "doc glass" });
    const list = h("div", { class: "side-list" });
    let current = null;
    const overview = () => {
      current = null;
      fill(main, h("h1", {}, "Every check"), h("p", { class: "lede" }, `${DATA.checks.length} checks. Each answers one question about your data. Pick one to see every setting, an example and what its results mean.`),
        ...DATA.groups.flatMap(g => [h("h2", {}, g.title), h("div", { class: "check-grid" }, DATA.checks.filter(c => c.group === g.id).map(c =>
          h("button", { type: "button", class: "check-tile glass", style: { "--g": GROUP_COLOR[c.group] }, onclick: () => detail(c) }, h("strong", {}, c.label), h("span", {}, c.question), h("span", { class: "kind-name" }, c.kind))))]));
      drawList();
    };
    const detail = c => {
      current = c;
      const fieldRows = c.fields.map(f => h("tr", {},
        h("td", {}, h("code", {}, f.name)),
        h("td", {}, f.required === true ? "Yes" : f.required === "file" ? "Yes, unless the file has a key" : "No"),
        h("td", {}, f.default === null || f.default === undefined ? "" : h("code", {}, JSON.stringify(f.default))),
        h("td", {}, f.help, f.options.length && f.widget !== "multi" ? h("div", { class: "help" }, "One of: " + f.options.join(", ")) : null),
        h("td", {}, f.example ? h("code", {}, String(f.example)) : "")));
      const template = DATA.templates.find(t => t.file === c.template);
      fill(main, 
        h("div", { class: "row", style: { marginBottom: "6px" } }, button("All checks", { cls: "sm ghost", icon: "up", onclick: overview }), h("span", { class: "badge", style: { background: `color-mix(in srgb, ${GROUP_COLOR[c.group]} 12%, white)`, color: GROUP_COLOR[c.group] } }, c.groupTitle)),
        h("h1", {}, c.label), h("p", { class: "lede" }, h("strong", {}, c.question), " ", h("span", { html: c.intro })),
        h("div", { class: "doc-actions" }, button("Add to my file", { cls: "primary", icon: "plus", onclick: () => addTest(c.label) }),
          template ? button("Open its template", { icon: "open", onclick: () => openText(template.text, template.file) }) : null,
          button("Examples", { icon: "search", onclick: () => openExamples(c.kind.replace(/_/g, "-")) })),
        h("h2", {}, "Settings"),
        h("table", {}, h("thead", {}, h("tr", {}, ["Setting", "Required", "Default", "Meaning", "Example"].map(x => h("th", {}, x)))), h("tbody", {}, fieldRows)),
        h("p", { class: "hint" }, `In a full suite it is kind: ${c.kind}. Checklist name: ${c.label}.`),
        c.command ? [h("h2", {}, "As one command"), snippet(c.command, "console")] : null,
        template ? [h("h2", {}, "In a file"), snippet(template.text.split("\ntests:\n")[1] ? "tests:\n" + template.text.split("\ntests:\n")[1] : template.text, "yaml", [button("Add to my file", { cls: "sm", icon: "plus", onclick: () => addTests(template.text) })])] : null,
        c.results.length ? [h("h2", {}, "What the results mean"), h("table", {}, h("thead", {}, h("tr", {}, h("th", {}, "Result"), h("th", {}, "Meaning"))),
          h("tbody", {}, c.results.map(([r, m]) => h("tr", {}, h("td", {}, h("code", {}, r)), h("td", { html: m })))))] : null,
        c.notes ? h("div", { html: c.notes }) : null);
      main.querySelectorAll("a[data-topic]").forEach(a => a.addEventListener("click", e => { e.preventDefault(); openExamples(a.dataset.topic); }));
      drawList();
      window.scrollTo({ top: 0, behavior: "smooth" });
    };
    const drawList = () => fill(list, 
      h("button", { type: "button", class: "side-item", "aria-current": String(!current), onclick: overview }, h("strong", {}, "All checks"), h("span", {}, "Overview by question")),
      ...DATA.groups.flatMap(g => [h("div", { class: "side-group" }, g.title), ...DATA.checks.filter(c => c.group === g.id).map(c =>
        h("button", { type: "button", class: "side-item", "aria-current": String(c === current), style: { "--g": GROUP_COLOR[c.group] }, onclick: () => detail(c) }, h("strong", {}, h("span", { class: "dotg" }), c.label)))]));
    overview();
    views.checks = { el: h("section", { class: "view", dataset: { view: "checks" }, hidden: true }, h("div", { class: "library" }, h("aside", { class: "side glass" }, list), main)), detail };
    return views.checks.el;
  }

  function openCheck(label) {
    switchView("checks");
    views.checks.detail(findCheck(label));
  }

  /* ---------- Examples view ---------- */

  function buildExamples() {
    const list = h("div", { class: "side-list" });
    const main = h("article", { class: "doc glass" });
    const search = h("input", { class: "input search", placeholder: "Search all examples", "aria-label": "Search examples" });
    const byCheck = new Map(DATA.checks.map(c => [c.kind.replace(/_/g, "-"), c]));
    const textOf = t => [t.title, ...t.intro.map(i => i.text || i.html || ""), ...t.sections.flatMap(s => [s.heading, ...s.items.map(i => i.text || i.html || "")])].join(" ").toLowerCase();
    const index = DATA.examples.map(t => ({ t, text: textOf(t) }));
    let current = DATA.examples.find(t => t.id === "incremental") || DATA.examples[0];
    const groupOf = t => byCheck.has(t.id) ? "Checks" : ["incremental", "snapshots", "load-verification", "scenarios", "quick-checks", "agent-jobs"].includes(t.id) ? "Workflows" : "Settings and more";
    const count = t => t.sections.reduce((n, s) => n + s.items.filter(i => i.type === "code").length, t.intro.filter(i => i.type === "code").length);
    const drawList = () => {
      const q = search.value.trim().toLowerCase();
      fill(list, ...["Workflows", "Checks", "Settings and more"].flatMap(g => {
        const items = index.filter(x => groupOf(x.t) === g && (!q || x.text.includes(q))).map(x => x.t);
        if (!items.length) return [];
        return [h("div", { class: "side-group" }, g), ...items.map(t => {
          const check = byCheck.get(t.id);
          return h("button", { type: "button", class: "side-item", "aria-current": String(t === current), style: check ? { "--g": GROUP_COLOR[check.group] } : {}, onclick: () => { current = t; drawList(); drawTopic(); window.scrollTo({ top: 0, behavior: "smooth" }); } },
            h("strong", {}, check ? h("span", { class: "dotg" }) : null, check ? check.label : t.title.replace(/^[\w-]+: /, "").replace(/^./, c => c.toUpperCase())), h("span", {}, `${count(t)} examples`));
        })];
      }));
    };
    const renderItems = items => items.map(i => i.type === "prose" ? h("div", { html: i.html }) :
      snippet(i.text, i.lang, i.lang === "yaml" || i.lang === "yml" ? yamlActions(i.text) : []));
    const drawTopic = () => {
      const t = current;
      const q = search.value.trim().toLowerCase();
      const sections = q ? t.sections.filter(s => (s.heading + s.items.map(i => i.text || i.html).join(" ")).toLowerCase().includes(q)) : t.sections;
      fill(main, h("h1", {}, t.title.replace(/^[\w-]+: /, "").replace(/^./, c => c.toUpperCase())), ...renderItems(t.intro),
        q && sections.length < t.sections.length ? h("div", { class: "notice", style: { margin: "10px 0" } }, `${sections.length} of ${t.sections.length} sections match "${search.value}".`) : null,
        ...sections.flatMap(s => [h("h2", {}, s.heading), ...renderItems(s.items)]));
      main.querySelectorAll("a[data-topic]").forEach(a => a.addEventListener("click", e => { e.preventDefault(); openExamples(a.dataset.topic); }));
      main.classList.remove("view"); void main.offsetWidth; main.classList.add("view");
    };
    search.addEventListener("input", () => {
      const q = search.value.trim().toLowerCase();
      if (q && !index.find(x => x.t === current).text.includes(q)) { const hit = index.find(x => x.text.includes(q)); if (hit) current = hit.t; }
      drawList(); drawTopic();
    });
    drawList();
    drawTopic();
    views.examples = {
      el: h("section", { class: "view", dataset: { view: "examples" }, hidden: true }, h("div", { class: "library" }, h("aside", { class: "side glass" }, search, list), main)),
      open: id => { const t = DATA.examples.find(x => x.id === id); if (t) { current = t; search.value = ""; drawList(); drawTopic(); } },
    };
    return views.examples.el;
  }

  function openExamples(id) {
    switchView("examples");
    views.examples.open(id);
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  /* ---------- Shell ---------- */

  function switchView(name) {
    document.querySelectorAll(".tab").forEach(t => t.setAttribute("aria-selected", String(t.dataset.view === name)));
    for (const [key, v] of Object.entries(views)) if (v.el) {
      const on = key === name;
      if (on && v.el.hidden) { v.el.hidden = false; v.el.classList.remove("view"); void v.el.offsetWidth; v.el.classList.add("view"); }
      else v.el.hidden = !on;
    }
    moveInk();
    if (name === "builder" && editor) editor.paint();
    if (location.hash !== "#" + name) history.replaceState(null, "", "#" + name);
  }

  function moveInk() {
    const active = document.querySelector('.tab[aria-selected="true"]');
    const ink = document.querySelector(".tab-ink");
    if (!active || !ink) return;
    ink.style.width = active.offsetWidth + "px";
    ink.style.transform = `translateX(${active.offsetLeft}px)`;
  }

  function helpModal() {
    modal(h("div", {},
      h("h2", {}, "How it works"),
      h("p", { class: "hint", style: { marginTop: 0 } }, "This page writes etl-verify test files. It has no server: nothing you type leaves this browser, and your current file is kept here until you start a new one."),
      h("ol", { class: "steps" },
        h("li", {}, h("div", {}, h("strong", {}, "Describe the load. "), "Enter the server, the source and target tables and the key. Start from a template if one is close.")),
        h("li", {}, h("div", {}, h("strong", {}, "Add checks. "), "Each check answers one question. Add only the settings you need with the + buttons. The editor on the right shows the file as you go, and you can type there too.")),
        h("li", {}, h("div", {}, h("strong", {}, "Download and run. "), "Fix anything under Problems, download the file, then use the commands under Run it."))),
      h("p", { class: "hint" }, "Keyboard: Ctrl+S downloads, Ctrl+Z and Ctrl+Y undo and redo outside a text box. In the editor, Tab indents and Esc leaves it."),
      h("p", { class: "hint" }, "The form builds checklist files. Full suites (version: 1) and test data plans open as text in the editor."),
      h("div", { class: "row", style: { justifyContent: "flex-end" } }, button("Start with an example file", { onclick: () => { document.querySelector(".overlay").remove(); state.doc = clone(STARTER); state.file = "customer-load.yaml"; views.builder.fileName.value = state.file; switchView("builder"); changed("all"); } }))));
  }

  function init() {
    load();
    lastSnapshot = JSON.stringify(state.doc);
    const app = document.getElementById("app");
    app.append(buildBuilder(), buildTemplates(), buildChecks(), buildExamples());
    document.querySelectorAll(".tab").forEach(t => t.addEventListener("click", () => switchView(t.dataset.view)));
    document.querySelector(".tab[data-view='templates']").append(h("span", { class: "count" }, DATA.templates.length));
    document.querySelector(".tab[data-view='checks']").append(h("span", { class: "count" }, DATA.checks.length));
    document.getElementById("help-btn").addEventListener("click", helpModal);
    window.addEventListener("resize", moveInk);
    document.addEventListener("keydown", e => {
      const mod = e.ctrlKey || e.metaKey;
      if (!mod) return;
      const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement.tagName);
      if (e.key.toLowerCase() === "s") { e.preventDefault(); downloadFile(); }
      else if (!typing && e.key.toLowerCase() === "z" && !e.shiftKey) { e.preventDefault(); undo(); }
      else if (!typing && (e.key.toLowerCase() === "y" || (e.key.toLowerCase() === "z" && e.shiftKey))) { e.preventDefault(); redo(); }
    });
    const start = location.hash.slice(1);
    switchView(views[start] ? start : "builder");
    if (document.fonts && document.fonts.ready) document.fonts.ready.then(moveInk);
    requestAnimationFrame(moveInk);
    if (!localStorage.getItem(STORE)) setTimeout(helpModal, 400);
    save();
  }

  // For tests: the checker and the writer.
  window.ETLBuilder = { problems, serialize, findCheck };
  init();
})();
