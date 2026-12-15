"use strict";
/* Lawh UI. Talks to Python through window.pywebview.api; every call returns {ok, data|error}. */
(() => {
  // ------------------------------------------------------------------ helpers
  const $ = (s, el = document) => el.querySelector(s);
  const $$ = (s, el = document) => Array.from(el.querySelectorAll(s));
  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const fmt = (n) => Number(n).toLocaleString("en-US");
  const ARABIC = /[؀-ۿ]/;

  const ICONS = {
    eye: '<path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
    logout: '<path d="M15 21h4a2 2 0 0 0 2-2V5a2 2 0 0 0-2-2h-4"/><path d="M8 17l-5-5 5-5"/><path d="M3 12h12"/>',
    code: '<path d="M16 18l6-6-6-6"/><path d="M8 6l-6 6 6 6"/>',
    search: '<circle cx="11" cy="11" r="7"/><path d="M21 21l-4.3-4.3"/>',
    refresh: '<path d="M21 12a9 9 0 1 1-2.6-6.4"/><path d="M21 4v5h-5"/>',
    plus: '<path d="M12 5v14M5 12h14"/>',
    trash: '<path d="M3 6h18"/><path d="M8 6V4h8v2"/><path d="M19 6l-1 14H6L5 6"/>',
    upload: '<path d="M12 15V3"/><path d="M7 8l5-5 5 5"/><path d="M5 21h14"/>',
    download: '<path d="M12 3v12"/><path d="M7 10l5 5 5-5"/><path d="M5 21h14"/>',
    undo: '<path d="M15 14l5-5-5-5"/><path d="M20 9H9a5 5 0 0 0 0 10h3"/>',
    save: '<path d="M5 3h11l5 5v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2z"/><path d="M7 3v5h8"/><path d="M7 21v-7h10v7"/>',
    lock: '<rect x="4" y="11" width="16" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/>',
    play: '<path d="M17 4L5 12l12 8z"/>',
    alert: '<path d="M12 3l10 18H2z"/><path d="M12 10v4M12 17.5v.5"/>',
    file: '<path d="M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9z"/><path d="M14 3v6h6"/>',
    db: '<ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v14c0 1.7 3.6 3 8 3s8-1.3 8-3V5"/><path d="M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3"/>',
    table: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M3 10h18M15 10v10"/>',
    view: '<path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
    chev: '<path d="M15 6l-6 6 6 6"/>',
    x: '<path d="M6 6l12 12M18 6L6 18"/>',
  };
  const icon = (name) => `<svg class="i" viewBox="0 0 24 24" aria-hidden="true">${ICONS[name] || ""}</svg>`;
  function decorateIcons(root = document) {
    $$("[data-icon]", root).forEach((el) => {
      if (el.dataset.iconDone) return;
      el.insertAdjacentHTML("afterbegin", icon(el.dataset.icon));
      el.dataset.iconDone = "1";
    });
  }

  // ------------------------------------------------------------------ API bridge
  let API = null;
  async function call(name, ...args) {
    const res = await API[name](...args);
    if (!res || !res.ok) {
      const err = new Error((res && res.error && res.error.message) || "حدث خطأ غير متوقع.");
      err.info = (res && res.error) || {};
      throw err;
    }
    return res.data;
  }

  const handlers = {};
  window.lawh = { emit: (event, payload) => handlers[event] && handlers[event](payload) };

  let busyCount = 0;
  function busy(text) {
    busyCount++;
    $("#busy-text").textContent = text || "جارٍ العمل…";
    $("#busy").hidden = false;
    let ended = false;
    return () => {
      if (ended) return;
      ended = true;
      busyCount = Math.max(0, busyCount - 1);
      if (!busyCount) $("#busy").hidden = true;
    };
  }
  async function guarded(fn, text) {
    const done = text ? busy(text) : () => {};
    try { return await fn(); } catch (e) { showError(e); return undefined; } finally { done(); }
  }

  function showError(err) {
    const info = err && err.info && err.info.message ? err.info
      : { message: "حدث خطأ غير متوقع في الواجهة.", details: String((err && err.stack) || err) };
    $("#error-message").textContent = info.message;
    const box = $("#error-details-box");
    box.hidden = !info.details;
    box.open = false;
    $("#error-details").textContent = info.details || "";
    const dlg = $("#dlg-error");
    if (!dlg.open) dlg.showModal();
  }

  function toast(message, kind = "", action = null) {
    const el = document.createElement("div");
    el.className = `toast ${kind}`;
    el.textContent = message;
    if (action) {
      const b = document.createElement("button");
      b.className = "link";
      b.style.cssText = "color:#fff;text-decoration:underline;margin-inline-start:10px";
      b.textContent = action.label;
      b.onclick = action.run;
      el.appendChild(b);
    }
    $("#toasts").appendChild(el);
    setTimeout(() => el.remove(), action ? 9000 : 4500);
  }

  function confirmDialog({ title, html, ok = "متابعة", danger = false }) {
    const dlg = $("#dlg-confirm");
    $("#confirm-title").textContent = title;
    $("#confirm-body").innerHTML = html;
    const okBtn = $("#confirm-ok");
    okBtn.textContent = ok;
    okBtn.className = `btn ${danger ? "danger" : "primary"}`;
    dlg.returnValue = "";
    dlg.showModal();
    $("#confirm-cancel").focus();
    return new Promise((resolve) => dlg.addEventListener("close", () => resolve(dlg.returnValue === "ok"), { once: true }));
  }

  // ------------------------------------------------------------------ state
  const S = {
    profiles: [], profileId: null, label: "", dbs: [],
    table: null, grid: null, search: "", total: 0,
    pending: { updates: new Map(), inserts: new Set(), deletes: new Map() },
    newCounter: 0, imp: null,
  };

  // ------------------------------------------------------------------ connect screen
  async function loadProfiles() {
    S.profiles = (await guarded(() => call("list_profiles"))) || [];
    renderSaved();
  }

  function renderSaved() {
    const ul = $("#saved-list");
    ul.innerHTML = S.profiles.map((p) => `
      <li class="saved-item${p.id === S.profileId ? " active" : ""}" data-id="${esc(p.id)}" tabindex="0">
        ${icon("db")}
        <div class="meta"><b>${esc(p.name)}</b><span>${esc(p.user)}@${esc(p.host)}:${esc(p.port)}</span></div>
        ${p.ssl ? '<span class="badge">مشفّر</span>' : ""}
        <button type="button" class="del" title="حذف هذا الاتصال" aria-label="حذف ${esc(p.name)}">${icon("trash")}</button>
      </li>`).join("");
    $("#saved-empty").hidden = S.profiles.length > 0;
  }

  function fillForm(p) {
    S.profileId = p ? p.id : null;
    $("#f-name").value = p ? p.name : "";
    $("#f-host").value = p ? p.host : "localhost";
    $("#f-port").value = p ? p.port : "3306";
    $("#f-user").value = p ? p.user : "root";
    $("#f-pass").value = "";
    $("#f-ssl").checked = p ? p.ssl : false;
    $("#f-remember").checked = true;
    $("#pass-hint").hidden = !(p && p.has_password);
    $("#form-title").textContent = p ? p.name : "اتصال جديد";
    $("#btn-new-conn").hidden = !p;
    setStatus("");
    renderSaved();
  }

  function formData() {
    return {
      profile_id: S.profileId, name: $("#f-name").value, host: $("#f-host").value, port: $("#f-port").value,
      user: $("#f-user").value, password: $("#f-pass").value, ssl: $("#f-ssl").checked, remember: $("#f-remember").checked,
    };
  }

  let lastConnectError = null;
  function setStatus(text, kind = "", withDetails = false) {
    const el = $("#connect-status");
    el.className = `status ${kind}`;
    el.textContent = text;
    if (withDetails) {
      const b = document.createElement("button");
      b.type = "button"; b.className = "link"; b.textContent = " تفاصيل";
      b.onclick = () => showError(lastConnectError);
      el.appendChild(b);
    }
  }

  async function testConnection() {
    setStatus("جارٍ الاختبار…");
    $("#btn-test").disabled = true;
    try {
      const r = await call("test_connection", formData());
      setStatus(`نجح الاتصال · MySQL ${r.server} · ${r.encrypted ? "مشفّر" : "غير مشفّر"}`, "ok");
    } catch (e) {
      lastConnectError = e;
      setStatus(e.message, "err", !!(e.info && e.info.details));
    } finally {
      $("#btn-test").disabled = false;
    }
  }

  async function connect(ev) {
    ev.preventDefault();
    setStatus("جارٍ الاتصال…");
    $("#btn-connect").disabled = true;
    try {
      const r = await call("connect", formData());
      $("#f-pass").value = "";
      setStatus("");
      enterApp(r);
    } catch (e) {
      lastConnectError = e;
      setStatus(e.message, "err", !!(e.info && e.info.details));
    } finally {
      $("#btn-connect").disabled = false;
    }
  }

  function enterApp(r) {
    S.label = r.label;
    S.profileId = r.profile_id;
    S.dbs = r.databases;
    $("#conn-label").textContent = r.label;
    $("#conn-secure").hidden = !r.encrypted;
    $("#connect-view").hidden = true;
    $("#app-view").hidden = false;
    showView("empty");
    renderTree();
    if (r.last_database && S.dbs.includes(r.last_database)) {
      const d = $(`#tree details[data-db="${CSS.escape(r.last_database)}"]`);
      if (d) d.open = true;
    }
  }

  async function disconnect() {
    if (!(await confirmLoseChanges())) return;
    await guarded(() => call("disconnect"));
    destroyGrid();
    S.table = null;
    $("#app-view").hidden = true;
    $("#connect-view").hidden = false;
    await loadProfiles();
    const p = S.profiles.find((x) => x.id === S.profileId);
    fillForm(p || null);
  }

  // ------------------------------------------------------------------ tree
  function renderTree() {
    const tree = $("#tree");
    if (!S.dbs.length) {
      tree.innerHTML = '<p class="note">لا توجد قواعد بيانات متاحة لهذا المستخدم.</p>';
      return;
    }
    tree.innerHTML = S.dbs.map((db) => `
      <details class="db" data-db="${esc(db)}">
        <summary>${icon("chev").replace('class="i"', 'class="i chev"')}${icon("db")}<span>${esc(db)}</span></summary>
        <div class="tables"><p class="note">جارٍ التحميل…</p></div>
      </details>`).join("");
    $$("#tree details.db").forEach((d) => d.addEventListener("toggle", () => {
      if (d.open && !d.dataset.loaded) loadTables(d);
      if (d.open) call("remember_database", S.profileId, d.dataset.db).catch(() => {});
    }));
  }

  async function loadTables(details, force = false) {
    if (details.dataset.loaded && !force) return;
    const db = details.dataset.db;
    const box = $(".tables", details);
    try {
      const tables = await call("list_tables", db);
      details.dataset.loaded = "1";
      box.innerHTML = tables.length ? tables.map((t) => `
        <button class="tbl" data-db="${esc(db)}" data-table="${esc(t.name)}" title="${t.is_view ? "عرض (View) · للقراءة فقط" : esc(t.name)}">
          ${icon(t.is_view ? "view" : "table")}<span>${esc(t.name)}</span>
        </button>`).join("") : '<p class="note">لا توجد جداول.</p>';
      applyTreeFilter();
      markActiveTable();
    } catch (e) {
      box.innerHTML = `<p class="note">${esc(e.message)}</p>`;
    }
  }

  async function refreshTree(db = null) {
    const dbs = await guarded(() => call("list_databases"));
    if (dbs && dbs.join("\n") !== S.dbs.join("\n")) {
      const open = $$("#tree details.db[open]").map((d) => d.dataset.db);
      S.dbs = dbs;
      renderTree();
      open.forEach((name) => { const d = $(`#tree details[data-db="${CSS.escape(name)}"]`); if (d) d.open = true; });
      return;
    }
    $$("#tree details.db").forEach((d) => {
      if (d.dataset.loaded && (db === null || d.dataset.db === db)) loadTables(d, true);
    });
  }

  function applyTreeFilter() {
    const q = $("#tree-filter").value.trim().toLowerCase();
    $$("#tree details.db").forEach((d) => {
      let any = false;
      $$(".tbl", d).forEach((b) => {
        const hit = !q || b.dataset.table.toLowerCase().includes(q);
        b.hidden = !hit;
        any = any || hit;
      });
      d.hidden = !!q && !any && !d.dataset.db.toLowerCase().includes(q);
    });
  }

  function markActiveTable() {
    $$("#tree .tbl").forEach((b) => b.classList.toggle("active",
      !!S.table && b.dataset.db === S.table.database && b.dataset.table === S.table.table));
  }

  // ------------------------------------------------------------------ views
  function showView(name) {
    $("#empty-view").hidden = name !== "empty";
    $("#table-view").hidden = name !== "table";
    $("#sql-view").hidden = name !== "sql";
  }

  // ------------------------------------------------------------------ pending changes
  const P = S.pending;
  const norm = (v) => (v === null || v === undefined ? "" : String(v));

  function pendingCount() {
    let n = P.inserts.size + P.deletes.size;
    P.updates.forEach((u, rid) => { if (!P.deletes.has(rid)) n += Object.keys(u.values).length; });
    return n;
  }
  function resetPending() {
    P.updates.clear(); P.inserts.clear(); P.deletes.clear();
    updatePending();
  }
  function updatePending() {
    const n = pendingCount();
    $("#pending").hidden = n === 0;
    $("#pending-text").textContent = n === 1 ? "تغيير واحد غير محفوظ" : `${fmt(n)} تغييرات غير محفوظة`;
    $("#grid-wrap").classList.toggle("locked", n > 0);
    $("#pending-note").hidden = n === 0;
    $("#t-search").disabled = n > 0;
    $("#btn-refresh").disabled = false;
    call("set_unsaved", n).catch(() => {});
  }
  async function confirmLoseChanges() {
    if (!pendingCount()) return true;
    const ok = await confirmDialog({
      title: "تغييرات غير محفوظة",
      html: "<p>لديك تغييرات لم تُحفظ بعد. إذا تابعت ستضيع هذه التغييرات.</p>",
      ok: "تجاهل التغييرات", danger: true,
    });
    if (ok) resetPending();
    return ok;
  }

  // ------------------------------------------------------------------ table grid
  function destroyGrid() {
    if (S.grid) { S.grid.destroy(); S.grid = null; }
  }

  async function openTable(db, table) {
    if (!(await confirmLoseChanges())) return;
    const meta = await guarded(() => call("open_table", db, table), "جارٍ فتح الجدول…");
    if (!meta) return;
    S.table = meta;
    S.search = "";
    S.total = 0;
    $("#t-search").value = "";
    resetPending();
    $("#t-name").textContent = meta.table;
    $("#t-db").textContent = meta.database;
    $("#t-readonly").hidden = meta.editable;
    $("#t-readonly-reason").hidden = !meta.readonly_reason;
    $("#t-readonly-reason").textContent = meta.readonly_reason || "";
    $("#btn-add").disabled = !meta.editable;
    $("#btn-del").disabled = true;
    showView("table");
    markActiveTable();
    buildGrid(meta);
  }

  function cellFormatter(cell) {
    const data = cell.getRow().getData();
    const v = cell.getValue();
    cell.getElement().classList.toggle("cell-dirty", isDirty(data.__rid, cell.getField()));
    if (v === null || v === undefined) return data.__new ? "" : '<span class="cell-null">فارغ</span>';
    const s = String(v);
    return ARABIC.test(s) ? esc(s) : `<span class="cell-ltr">${esc(s)}</span>`;
  }

  function isDirty(rid, field) {
    const u = P.updates.get(rid);
    return !!u && Object.prototype.hasOwnProperty.call(u.values, field);
  }

  const TABULATOR_AR = {
    ar: {
      data: { loading: "جارٍ التحميل…", error: "تعذّر التحميل" },
      pagination: {
        page_size: "صفوف في الصفحة", page_title: "عرض الصفحة", first: "الأولى", first_title: "الصفحة الأولى",
        last: "الأخيرة", last_title: "الصفحة الأخيرة", prev: "السابقة", prev_title: "الصفحة السابقة",
        next: "التالية", next_title: "الصفحة التالية", all: "الكل",
        counter: { showing: "عرض", of: "من", rows: "صف", pages: "صفحة" },
      },
      headerFilters: { default: "تصفية…" },
    },
  };

  function buildGrid(meta) {
    destroyGrid();
    const columns = meta.columns.map((c) => ({
      title: c.name,
      field: c.field,
      titleFormatter: () => `<span class="col-title"><span>${c.pk ? '<span class="pk" title="مفتاح أساسي">● </span>' : ""}${esc(c.name)}</span><small>${esc(c.kind)}${c.nullable ? "" : " · إلزامي"}</small></span>`,
      headerFilter: "input",
      headerFilterPlaceholder: "تصفية…",
      headerSort: true,
      editor: meta.editable ? (c.max_length && c.max_length > 255 ? "textarea" : "input") : false,
      editable: (cell) => meta.editable && !P.deletes.has(cell.getRow().getData().__rid),
      formatter: cellFormatter,
      minWidth: 90,
      maxInitialWidth: 320,
    }));

    S.grid = new Tabulator("#grid", {
      height: "100%",
      layout: "fitDataFill",
      textDirection: "rtl",
      index: "__rid",
      placeholder: "لا توجد صفوف",
      locale: "ar",
      langs: TABULATOR_AR,
      pagination: true,
      paginationMode: "remote",
      paginationSize: 100,
      paginationSizeSelector: [50, 100, 250, 500],
      paginationCounter: "rows",
      sortMode: "remote",
      filterMode: "remote",
      ajaxURL: "lawh://rows",
      ajaxRequestFunc: loadPage,
      selectableRows: meta.editable,
      editTriggerEvent: "dblclick",
      rowFormatter: (row) => {
        const d = row.getData();
        row.getElement().classList.toggle("row-new", !!d.__new);
        row.getElement().classList.toggle("row-deleted", P.deletes.has(d.__rid));
      },
      columns,
    });
    S.grid.on("cellEdited", onCellEdited);
    S.grid.on("rowSelectionChanged", (_data, rows) => { $("#btn-del").disabled = !meta.editable || !rows.length; });
  }

  async function loadPage(_url, _config, params) {
    const t = S.table;
    const req = {
      db: t.database, table: t.table, page: params.page, size: params.size, search: S.search,
      filters: (params.filter || []).map((f) => ({ field: f.field, value: f.value })),
      sort: (params.sort || []).map((s) => ({ field: s.field, dir: s.dir })),
    };
    try {
      const r = await call("fetch_page", req);
      S.total = r.last_row;
      const filtered = S.search || req.filters.some((f) => f.value);
      $("#t-count").textContent = `${fmt(r.last_row)} ${filtered ? "صف مطابق" : "صف"}`;
      return { last_page: r.last_page, last_row: r.last_row, data: r.data };
    } catch (e) {
      showError(e);
      return { last_page: 1, last_row: 0, data: [] };
    }
  }

  function reloadGrid(page = null) {
    if (!S.grid) return Promise.resolve();
    return S.grid.setPage(page || S.grid.getPage() || 1);
  }

  let restoring = false;
  function onCellEdited(cell) {
    if (restoring) return;
    const data = cell.getRow().getData();
    const field = cell.getField();
    if (!data.__new) {
      let u = P.updates.get(data.__rid);
      if (!u) { u = { key: data.__key, values: {}, original: {} }; P.updates.set(data.__rid, u); }
      if (!(field in u.original)) u.original[field] = cell.getOldValue();
      if (norm(cell.getValue()) === norm(u.original[field])) {
        const original = u.original[field];
        delete u.values[field];
        delete u.original[field];
        if (!Object.keys(u.values).length) P.updates.delete(data.__rid);
        if (original === null && cell.getValue() !== null) {  // opened an empty cell and left it empty
          restoring = true;
          try { cell.setValue(null); } finally { restoring = false; }
        }
      } else {
        u.values[field] = cell.getValue();
      }
    }
    cell.getRow().reformat();
    updatePending();
  }

  function addRow() {
    if (!S.table || !S.table.editable) return;
    const rid = `new-${++S.newCounter}`;
    S.grid.addRow({ __rid: rid, __new: true }, true).then((row) => {
      P.inserts.add(rid);
      updatePending();
      row.scrollTo();
      const col = S.table.columns.find((c) => !c.auto_increment);
      if (col) setTimeout(() => row.getCell(col.field).edit(), 50);
    });
  }

  function deleteSelected() {
    const rows = S.grid.getSelectedRows();
    rows.forEach((row) => {
      const d = row.getData();
      if (d.__new) { P.inserts.delete(d.__rid); row.delete(); return; }
      if (P.deletes.has(d.__rid)) P.deletes.delete(d.__rid);
      else P.deletes.set(d.__rid, d.__key);
      row.deselect();
      row.reformat();
    });
    updatePending();
  }

  function fieldToName(field) {
    const c = S.table.columns.find((x) => x.field === field);
    return c ? c.name : field;
  }

  async function saveChanges() {
    const t = S.table;
    const updates = [];
    P.updates.forEach((u, rid) => {
      if (P.deletes.has(rid)) return;
      const values = {};
      Object.entries(u.values).forEach(([f, v]) => { values[fieldToName(f)] = v; });
      updates.push({ key: u.key, values });
    });
    const inserts = [];
    P.inserts.forEach((rid) => {
      const row = S.grid.getRow(rid);
      if (!row) return;
      const values = {};
      Object.entries(row.getData()).forEach(([f, v]) => { if (!f.startsWith("__")) values[fieldToName(f)] = v; });
      inserts.push(values);
    });
    const deletes = Array.from(P.deletes.values());
    if (deletes.length) {
      const ok = await confirmDialog({
        title: "تأكيد الحذف",
        html: `<p>سيُحذف ${deletes.length === 1 ? "صف واحد" : `${fmt(deletes.length)} صفوف`} نهائياً من الجدول «${esc(t.table)}». لا يمكن التراجع بعد الحفظ.</p>`,
        ok: "احفظ واحذف", danger: true,
      });
      if (!ok) return;
    }
    const r = await guarded(() => call("save_changes", { db: t.database, table: t.table, updates, inserts, deletes }), "جارٍ الحفظ…");
    if (!r) return;
    const parts = [];
    if (r.updated) parts.push(`${fmt(r.updated)} صف معدّل`);
    if (r.inserted) parts.push(`${fmt(r.inserted)} صف مضاف`);
    if (r.deleted) parts.push(`${fmt(r.deleted)} صف محذوف`);
    toast(`حُفظت التغييرات: ${parts.join("، ") || "لا شيء"}`, "ok");
    resetPending();
    reloadGrid();
  }

  async function discardChanges() {
    resetPending();
    await reloadGrid();
  }

  let searchTimer = null;
  function onSearch() {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => {
      S.search = $("#t-search").value.trim();
      reloadGrid(1);
    }, 350);
  }

  // ------------------------------------------------------------------ SQL editor
  async function openSql() {
    if (!(await confirmLoseChanges())) return;
    showView("sql");
    S.table = null;
    markActiveTable();
    const current = await guarded(() => call("current_database"));
    const sel = $("#sql-db");
    sel.innerHTML = `<option value="">— بدون —</option>` + S.dbs.map((d) => `<option${d === current ? " selected" : ""}>${esc(d)}</option>`).join("");
    $("#sql-text").focus();
  }

  async function runSql(confirmed = false) {
    const ta = $("#sql-text");
    const selected = ta.value.substring(ta.selectionStart, ta.selectionEnd);
    const sql = selected.trim() ? selected : ta.value;
    const done = busy("جارٍ تشغيل الأمر…");
    $("#btn-run").disabled = true;
    try {
      const r = await call("run_sql", sql, confirmed);
      renderSqlResults(r.results);
      if (r.database !== undefined) syncSqlDb(r.database);
      if (r.results.some((x) => !x.is_query)) refreshTree();
    } catch (e) {
      if (e.info && e.info.warnings) {
        done();
        const items = e.info.warnings.map((w) => `<li><span>${esc(w.message)}</span><code>${esc(w.statement)}</code></li>`).join("");
        const ok = await confirmDialog({ title: "هذا الأمر قد يحذف أو يغيّر بيانات كثيرة",
          html: `<ul class="warn-list">${items}</ul>`, ok: "نفّذ رغم ذلك", danger: true });
        $("#btn-run").disabled = false;
        if (ok) return runSql(true);
        return;
      }
      showError(e);
    } finally {
      done();
      $("#btn-run").disabled = false;
    }
  }

  function syncSqlDb(db) {
    const sel = $("#sql-db");
    if (db && !Array.from(sel.options).some((o) => o.value === db)) sel.insertAdjacentHTML("beforeend", `<option>${esc(db)}</option>`);
    sel.value = db || "";
  }

  const sqlGrids = [];
  function renderSqlResults(results) {
    sqlGrids.splice(0).forEach((g) => g.destroy());
    const box = $("#sql-results");
    box.innerHTML = "";
    results.forEach((r, i) => {
      const el = document.createElement("div");
      if (!r.is_query) {
        el.className = "result msg";
        el.innerHTML = `تم تنفيذ الأمر · ${r.affected === 1 ? "صف واحد تأثر" : `${fmt(r.affected)} صف تأثر`} <code>${esc(r.sql)}</code>`;
        box.appendChild(el);
        return;
      }
      el.className = "result";
      el.innerHTML = `<div class="r-head"><b>${fmt(r.rows.length)} صف</b>${r.truncated ? '<span class="badge warn">تُعرض أول 1,000 صف فقط</span>' : ""}<bdi class="muted num" dir="ltr">${r.elapsed_ms} ms</bdi><code>${esc(r.sql)}</code></div><div class="r-grid" id="r-grid-${i}"></div>`;
      box.appendChild(el);
      const data = r.rows.map((row) => Object.fromEntries(row.map((v, j) => [`c${j}`, v])));
      sqlGrids.push(new Tabulator(`#r-grid-${i}`, {
        data, layout: "fitDataFill", textDirection: "rtl", maxHeight: 360, placeholder: "لا توجد نتائج",
        locale: "ar", langs: TABULATOR_AR,
        columns: r.columns.map((name, j) => ({ title: name, field: `c${j}`, formatter: cellFormatter, minWidth: 80, maxInitialWidth: 320 })),
      }));
    });
  }

  // ------------------------------------------------------------------ import
  async function startImport() {
    const path = await guarded(() => call("pick_open_file"));
    if (!path) return;
    await previewImport(path, null);
  }

  async function previewImport(path, sheet) {
    const t = S.table;
    const db = t ? t.database : ($("#tree details.db[open]") || {}).dataset?.db || S.dbs[0];
    if (!db) { showError({ info: { message: "افتح قاعدة بيانات أولاً لاختيار مكان الاستيراد." } }); return; }
    const p = await guarded(() => call("import_preview", path, sheet, db, t ? t.table : null), "جارٍ قراءة الملف…");
    if (!p) return;
    S.imp = { ...p, db };
    $("#imp-file").textContent = p.file_name;
    $("#imp-sheet").innerHTML = p.sheet_names.map((s) => `<option${s === p.sheet ? " selected" : ""}>${esc(s)}</option>`).join("");
    $("#imp-rows").textContent = `${fmt(p.total_rows)} صف`;
    const canAppend = !!(t && p.target_columns);
    $("#imp-append").disabled = !canAppend;
    $("#imp-target").textContent = t ? `«${t.table}»` : "";
    $("#imp-new-name").value = p.new_table_name || "";
    const matches = canAppend ? Object.values(p.mapping).filter(Boolean).length : 0;
    (canAppend && matches ? $("#imp-append") : $("#imp-new")).checked = true;
    $("#imp-progress").hidden = true;
    $("#imp-run").disabled = false;
    $("#imp-cancel").disabled = false;
    renderMap();
    const dlg = $("#dlg-import");
    if (!dlg.open) dlg.showModal();
  }

  function importMode() { return $("#imp-new").checked ? "new_table" : "append"; }

  function renderMap() {
    const p = S.imp;
    const mode = importMode();
    $("#imp-id-line").hidden = mode !== "new_table";
    $("#imp-new-name").disabled = mode !== "new_table";
    $("#imp-target-head").textContent = mode === "append" ? "العمود في الجدول" : "اسم العمود في الجدول الجديد";
    const sample = (i) => {
      const row = p.sample.find((r) => r[i] !== null && r[i] !== undefined);
      return row ? String(row[i]) : "";
    };
    $("#imp-map").innerHTML = p.headers.map((h, i) => {
      let target;
      if (mode === "append") {
        const opts = p.target_columns.map((c) =>
          `<option value="${esc(c.name)}"${p.mapping[h] === c.name ? " selected" : ""}>${esc(c.name)} — ${esc(c.kind)}${c.required ? " (إلزامي)" : ""}</option>`).join("");
        target = `<select data-h="${esc(h)}"><option value="">— تخطَّ هذا العمود —</option>${opts}</select>`;
      } else {
        target = `<input data-h="${esc(h)}" value="${esc(h)}" placeholder="اتركه فارغاً لتخطّيه" dir="auto"> <span class="kind">${esc(p.kinds[i])}</span>`;
      }
      return `<tr><td><b>${esc(h)}</b></td><td class="sample" title="${esc(sample(i))}">${esc(sample(i))}</td><td>${target}</td></tr>`;
    }).join("");
  }

  async function runImport() {
    const p = S.imp;
    if (!p) return;
    const mode = importMode();
    const mapping = {};
    $$("#imp-map [data-h]").forEach((el) => { mapping[el.dataset.h] = el.value.trim() || null; });
    const table = mode === "append" ? S.table.table : $("#imp-new-name").value.trim();
    $("#imp-run").disabled = true;
    $("#imp-cancel").disabled = true;
    showProgress("#imp-progress", 0, p.total_rows);
    const done = busy("جارٍ الاستيراد…");
    try {
      const r = await call("import_run", { path: p.path, sheet: p.sheet, mode, db: p.db, table, mapping, add_id: $("#imp-add-id").checked });
      $("#dlg-import").close();
      toast(`استُورد ${fmt(r.inserted)} صف إلى «${r.table}»`, "ok");
      if (r.created_table) {
        await refreshTree(p.db);
        const d = $(`#tree details[data-db="${CSS.escape(p.db)}"]`);
        if (d) d.open = true;
        openTable(p.db, r.table);
      } else {
        reloadGrid();
      }
    } catch (e) {
      $("#imp-progress").hidden = true;
      showError(e);
    } finally {
      done();
      $("#imp-run").disabled = false;
      $("#imp-cancel").disabled = false;
    }
  }

  function showProgress(sel, doneRows, total) {
    const box = $(sel);
    box.hidden = false;
    const pct = total ? Math.min(100, Math.round((doneRows / total) * 100)) : 0;
    $(".bar span", box).style.width = `${pct}%`;
    $(".num", box).textContent = `${fmt(doneRows)} / ${fmt(total)}`;
  }
  handlers.progress = ({ done, total }) => {
    const sel = $("#dlg-import").open ? "#imp-progress" : "#exp-progress";
    showProgress(sel, done, total);
  };

  // ------------------------------------------------------------------ export
  function currentFilters() {
    return S.grid ? S.grid.getHeaderFilters().map((f) => ({ field: f.field, value: f.value })) : [];
  }

  function startExport() {
    const t = S.table;
    if (!t) return;
    const filtered = !!S.search || currentFilters().some((f) => f.value);
    $("#exp-table").textContent = `«${t.table}»`;
    $("#exp-filtered").disabled = !filtered;
    $("#exp-filtered-count").textContent = filtered ? `(${fmt(S.total)} صف)` : "(لا يوجد بحث أو تصفية حالياً)";
    (filtered ? $("#exp-filtered") : $('input[name=exp-scope][value=all]')).checked = true;
    $("#exp-progress").hidden = true;
    $("#exp-run").disabled = false;
    $("#dlg-export").showModal();
  }

  async function runExport() {
    const t = S.table;
    const fmtSel = $("input[name=exp-fmt]:checked").value;
    const scope = $("input[name=exp-scope]:checked").value;
    const path = await guarded(() => call("pick_save_file", `${t.table}.${fmtSel}`, fmtSel));
    if (!path) return;
    $("#exp-run").disabled = true;
    $("#exp-cancel").disabled = true;
    showProgress("#exp-progress", 0, scope === "filtered" ? S.total : 0);
    const done = busy("جارٍ التصدير…");
    try {
      const sort = S.grid ? S.grid.getSorters().map((s) => ({ field: s.field, dir: s.dir })) : [];
      const r = await call("export_run", { db: t.database, table: t.table, path, fmt: fmtSel, scope, search: S.search, filters: currentFilters(), sort });
      $("#dlg-export").close();
      toast(`صُدّر ${fmt(r.rows)} صف`, "ok", { label: "إظهار الملف", run: () => call("show_in_folder", r.path).catch(showError) });
    } catch (e) {
      $("#exp-progress").hidden = true;
      showError(e);
    } finally {
      done();
      $("#exp-run").disabled = false;
      $("#exp-cancel").disabled = false;
    }
  }

  // ------------------------------------------------------------------ wiring
  function wire() {
    decorateIcons();
    $("#connect-form").addEventListener("submit", connect);
    $("#btn-test").addEventListener("click", testConnection);
    $("#btn-new-conn").addEventListener("click", () => fillForm(null));
    $("#btn-eye").addEventListener("click", () => {
      const f = $("#f-pass");
      f.type = f.type === "password" ? "text" : "password";
      $("#btn-eye").setAttribute("aria-label", f.type === "password" ? "إظهار كلمة المرور" : "إخفاء كلمة المرور");
    });
    $("#saved-list").addEventListener("click", async (ev) => {
      const li = ev.target.closest(".saved-item");
      if (!li) return;
      const p = S.profiles.find((x) => x.id === li.dataset.id);
      if (ev.target.closest(".del")) {
        const ok = await confirmDialog({ title: "حذف الاتصال المحفوظ", html: `<p>سيُحذف الاتصال «${esc(p.name)}» وكلمة مروره المحفوظة من هذا الجهاز. لن يتأثر الخادم.</p>`, ok: "حذف", danger: true });
        if (!ok) return;
        await guarded(() => call("delete_profile", p.id));
        if (S.profileId === p.id) fillForm(null);
        loadProfiles();
        return;
      }
      fillForm(p);
      if (p.has_password) $("#btn-connect").focus(); else $("#f-pass").focus();
    });
    $("#saved-list").addEventListener("dblclick", (ev) => {
      const li = ev.target.closest(".saved-item");
      if (li && !ev.target.closest(".del")) $("#connect-form").requestSubmit();
    });

    $("#btn-disconnect").addEventListener("click", disconnect);
    $("#btn-logs").addEventListener("click", () => guarded(() => call("open_logs")));
    $("#tree").addEventListener("click", (ev) => {
      const b = ev.target.closest(".tbl");
      if (b) openTable(b.dataset.db, b.dataset.table);
    });
    $("#tree-filter").addEventListener("input", applyTreeFilter);
    $("#btn-sql").addEventListener("click", openSql);

    $("#t-search").addEventListener("input", onSearch);
    $("#btn-refresh").addEventListener("click", async () => { if (await confirmLoseChanges()) reloadGrid(); });
    $("#btn-add").addEventListener("click", addRow);
    $("#btn-del").addEventListener("click", deleteSelected);
    $("#btn-save").addEventListener("click", saveChanges);
    $("#btn-discard").addEventListener("click", discardChanges);
    $("#btn-import").addEventListener("click", startImport);
    $("#btn-export").addEventListener("click", startExport);

    $("#btn-run").addEventListener("click", () => runSql(false));
    $("#sql-text").addEventListener("keydown", (ev) => {
      if (ev.key === "Enter" && (ev.ctrlKey || ev.metaKey)) { ev.preventDefault(); runSql(false); }
    });
    $("#sql-db").addEventListener("change", (ev) => {
      if (ev.target.value) guarded(() => call("use_database", ev.target.value));
    });

    $("#imp-sheet").addEventListener("change", (ev) => previewImport(S.imp.path, ev.target.value));
    $$("input[name=imp-mode]").forEach((r) => r.addEventListener("change", renderMap));
    $("#imp-run").addEventListener("click", runImport);
    $("#exp-run").addEventListener("click", runExport);
    $("#btn-copy-details").addEventListener("click", () => {
      navigator.clipboard.writeText($("#error-details").textContent).then(() => toast("نُسخت التفاصيل")).catch(() => {});
    });

    document.addEventListener("keydown", (ev) => {
      if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === "s" && !$("#table-view").hidden && pendingCount()) {
        ev.preventDefault();
        saveChanges();
      }
    });
  }

  window.addEventListener("error", (ev) => { if (API) call("log_client_error", `${ev.message} @${ev.filename}:${ev.lineno}`).catch(() => {}); });
  window.addEventListener("unhandledrejection", (ev) => {
    if (API) call("log_client_error", String(ev.reason && (ev.reason.stack || ev.reason))).catch(() => {});
  });

  async function init() {
    if (API) return;
    API = window.pywebview.api;
    wire();
    const info = await guarded(() => call("app_info"));
    if (info) $("#app-version").innerHTML = `الإصدار <bdi dir="ltr">${esc(info.version)}</bdi>`;
    await loadProfiles();
    fillForm(null);
    $("#f-host").focus();
  }

  if (window.pywebview && window.pywebview.api) init();
  else window.addEventListener("pywebviewready", init);
})();
