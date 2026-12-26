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
    dots: '<circle cx="12" cy="5" r="1.6" fill="currentColor"/><circle cx="12" cy="12" r="1.6" fill="currentColor"/><circle cx="12" cy="19" r="1.6" fill="currentColor"/>',
    archive: '<rect x="3" y="4" width="18" height="5" rx="1"/><path d="M5 9v10a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1V9"/><path d="M10 13h4"/>',
    restore: '<path d="M3 12a9 9 0 1 0 2.6-6.4"/><path d="M3 4v5h5"/><path d="M12 8v4l3 2"/>',
    info: '<circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7.5v.5"/>',
    copy: '<rect x="8" y="8" width="13" height="13" rx="2"/><path d="M16 8V5a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h3"/>',
    folder: '<path d="M3 6a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
    check: '<path d="M4 12l5 5L20 6"/>',
    gear: '<circle cx="12" cy="12" r="3"/><path d="M12 2v3M12 19v3M4.2 4.2l2.1 2.1M17.7 17.7l2.1 2.1M2 12h3M19 12h3M4.2 19.8l2.1-2.1M17.7 6.3l2.1-2.1"/>',
    clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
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
    profiles: [], profileId: null, dbs: [],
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
    if (r.auto_pending) runAutoInBackground();  // the close-time automatic backup was skipped last time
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
        <summary>${icon("chev").replace('class="i"', 'class="i chev"')}${icon("db")}<span>${esc(db)}</span><button type="button" class="db-more" data-db="${esc(db)}" aria-haspopup="menu" aria-expanded="false" title="خيارات القاعدة" aria-label="خيارات قاعدة ${esc(db)}">${icon("dots")}</button></summary>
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
    $("#backups-view").hidden = name !== "backups";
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
  async function startImport(intoDb = null) {
    S.importDb = typeof intoDb === "string" ? intoDb : null;  // from a database's ⋮ menu
    const path = await guarded(() => call("pick_open_file"));
    if (!path) return;
    await previewImport(path, null);
  }

  async function previewImport(path, sheet) {
    const t = S.importDb && (!S.table || S.table.database !== S.importDb) ? null : S.table;
    const db = S.importDb || (t ? t.database : ($("#tree details.db[open]") || {}).dataset?.db || S.dbs[0]);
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
    if (!$(sel).closest("dialog").open) return;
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

  // ------------------------------------------------------------------ database ⋮ menu
  const fmtSize = (b) => {
    if (b < 1024) return `${fmt(b)} B`;
    const units = ["KB", "MB", "GB", "TB"];
    let v = b / 1024, i = 0;
    while (v >= 1024 && i < units.length - 1) { v /= 1024; i++; }
    return `${v.toFixed(v < 10 ? 1 : 0)} ${units[i]}`;
  };
  const ltr = (s) => `<bdi dir="ltr">${esc(s)}</bdi>`;
  // a Windows path with Arabic folder names: isolate every part so digits stay in order (2026-12-25, not 2-12-2026)
  const pathText = (p) => String(p).split("\\").map((part) => `\u2068${part}\u2069`).join("\\");
  let menuDb = null, menuBtn = null;

  function openDbMenu(db, anchor, x = null, y = null) {
    closeDbMenu();
    const m = $("#db-menu");
    menuDb = db;
    $("#db-menu-name").textContent = db;
    m.hidden = false;
    const w = m.offsetWidth, h = m.offsetHeight;
    let left, top;
    if (x !== null) { left = x - w; top = y; } else {
      const r = anchor.getBoundingClientRect();
      left = r.left; top = r.bottom + 4;
      menuBtn = anchor;
      anchor.setAttribute("aria-expanded", "true");
    }
    left = Math.max(8, Math.min(left, window.innerWidth - w - 8));
    if (top + h > window.innerHeight - 8) top = Math.max(8, (x !== null ? y : anchor.getBoundingClientRect().top - 4) - h);
    m.style.left = `${left}px`;
    m.style.top = `${top}px`;
    $("button", m).focus();
  }

  function closeDbMenu() {
    $("#db-menu").hidden = true;
    if (menuBtn) { menuBtn.setAttribute("aria-expanded", "false"); menuBtn = null; }
  }

  function dbMenuKeys(ev) {
    const items = $$("#db-menu button");
    const i = items.indexOf(document.activeElement);
    if (ev.key === "Escape") { const b = menuBtn; closeDbMenu(); if (b) b.focus(); ev.preventDefault(); }
    else if (ev.key === "ArrowDown") { items[(i + 1) % items.length].focus(); ev.preventDefault(); }
    else if (ev.key === "ArrowUp") { items[(i - 1 + items.length) % items.length].focus(); ev.preventDefault(); }
    else if (ev.key === "Home") { items[0].focus(); ev.preventDefault(); }
    else if (ev.key === "End") { items[items.length - 1].focus(); ev.preventDefault(); }
    else if (ev.key === "Tab") closeDbMenu();
  }

  async function dbMenuAction(act) {
    const db = menuDb;
    closeDbMenu();
    if (!db) return;
    if (act === "backup") return openBackup(db);
    if (act === "restore") return openRestore(db);
    if (act === "history") return openBackups(db);
    if (act === "export") return exportDatabase(db);
    if (act === "import") return startImport(db);
    if (act === "info") return openInfo(db);
    if (act === "sql") {
      await openSql();
      if (!$("#sql-view").hidden) { syncSqlDb(db); await guarded(() => call("use_database", db)); }
      return;
    }
    if (act === "refresh") {
      const d = $(`#tree details[data-db="${CSS.escape(db)}"]`);
      if (d && !d.open) { d.open = true; return; }
      await refreshTree(db);
      return toast(`حُدّثت قائمة جداول «${db}»`);
    }
    if (act === "copy") {
      return navigator.clipboard.writeText(db).then(() => toast(`نُسخ الاسم «${db}»`)).catch(() => toast("تعذّر النسخ"));
    }
  }

  // one long job at a time (backup / restore / export); its dialog cannot be closed while it runs
  const JOB = { kind: null, dialog: null };
  function setJobBar(sel, pct, text) {
    $(`${sel} .bar span`).style.width = `${Math.max(0, Math.min(100, pct))}%`;
    $(`${sel} .job-text`).textContent = text;
  }
  handlers.job = (p) => {
    if (p.kind === "backup" && JOB.kind === "backup") {
      const label = p.phase === "view" ? "العرض" : "الجدول";
      setJobBar("#bk-running", p.count ? ((p.index - 1) / p.count) * 100 : 0,
        `${label} ${fmt(p.index)} من ${fmt(p.count)}: ${p.name} · ${fmt(p.rows)} صف حتى الآن`);
    } else if (p.kind === "restore" && JOB.kind === "restore") {
      setJobBar("#rs-running", p.total ? (p.done / p.total) * 100 : 0,
        `${fmtSize(p.done)} من ${fmtSize(p.total)}${p.name ? ` · الجدول ${p.name}` : ""}`);
    } else if (p.kind === "all" && JOB.kind === "all") {
      const inDb = p.count ? (p.index - 1) / p.count : 0;
      setJobBar("#ba-running", ((p.db_index - 1 + inDb) / p.db_count) * 100,
        `القاعدة ${fmt(p.db_index)} من ${fmt(p.db_count)}: ${p.db}${p.name ? ` · ${p.name}` : ""}`);
    } else if (p.kind === "auto" && (JOB.kind === "auto" || JOB.kind === "close")) {
      const inDb = p.count ? (p.index - 1) / p.count : 0;
      const text = `القاعدة ${fmt(p.db_index)} من ${fmt(p.db_count)}: ${p.db}${p.name ? ` · ${p.name}` : ""}`;
      if (JOB.kind === "close") setJobBar("#dlg-closing", ((p.db_index - 1 + inDb) / p.db_count) * 100, text);
      else $("#auto-text").textContent = `نسخة تلقائية: ${p.db}`;
    } else if (p.kind === "export" && JOB.kind === "export") {
      setJobBar("#dlg-job", p.count ? ((p.index - 1) / p.count) * 100 : 0,
        `الجدول ${fmt(p.index)} من ${fmt(p.count)}: ${p.name} · ${fmt(p.rows)} صف حتى الآن`);
    }
  };
  function jobStart(kind, dialog) { JOB.kind = kind; JOB.dialog = dialog; }
  function jobEnd() { JOB.kind = null; JOB.dialog = null; }
  const isCancel = (e) => e && /أُلغي/.test(e.message || "");

  // ---- backup
  async function openBackup(db) {
    const t = await guarded(() => call("backup_target", db));
    if (!t) return;
    S.bk = { db, path: t.path };
    $("#bk-db").textContent = db;
    $("#bk-path").textContent = pathText(t.path);
    $("#bk-setup").hidden = false;
    $("#bk-running").hidden = true;
    $("#bk-done").hidden = true;
    $("#bk-run").hidden = false;
    $("#bk-stop").hidden = true;
    $("#bk-open").hidden = true;
    $("#bk-close").hidden = false;
    $("#bk-close").textContent = "إلغاء";
    $("#dlg-backup").showModal();
    $("#bk-run").focus();
  }

  async function changeBackupPath() {
    const p = await guarded(() => call("pick_backup_save", S.bk.db));
    if (p) { S.bk.path = p; $("#bk-path").textContent = pathText(p); }
  }

  async function runBackup() {
    const { db, path } = S.bk;
    $("#bk-setup").hidden = true;
    $("#bk-running").hidden = false;
    $("#bk-run").hidden = true;
    $("#bk-close").hidden = true;
    $("#bk-stop").hidden = false;
    $("#bk-stop").disabled = false;
    $("#bk-stop").textContent = "إيقاف";
    setJobBar("#bk-running", 0, "جارٍ التحضير…");
    jobStart("backup", "#dlg-backup");
    try {
      const r = await call("backup_run", { db, path });
      S.bk.done = r;
      $("#bk-running").hidden = true;
      $("#bk-done").hidden = false;
      $("#bk-done-path").textContent = pathText(r.path);
      const parts = [`<span>الحجم <b>${ltr(fmtSize(r.size))}</b></span>`, `<span><b>${fmt(r.tables)}</b> جدول</span>`,
        `<span><b>${fmt(r.rows)}</b> صف</span>`];
      if (r.views) parts.push(`<span><b>${fmt(r.views)}</b> عرض</span>`);
      if (r.triggers) parts.push(`<span><b>${fmt(r.triggers)}</b> Trigger</span>`);
      if (r.routines) parts.push(`<span><b>${fmt(r.routines)}</b> إجراء/دالة</span>`);
      if (r.events) parts.push(`<span><b>${fmt(r.events)}</b> حدث مجدول</span>`);
      $("#bk-facts").innerHTML = parts.join("");
      const notes = [];
      if (r.skipped.length) notes.push(`لم تُنسخ هذه العناصر لأن صلاحياتك لا تسمح بقراءتها: <ul>${r.skipped.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>`);
      if (r.hidden.length) notes.push(`قد توجد عناصر لا يعرضها MySQL لهذا المستخدم أصلاً، فلن تكون في النسخة إن وُجدت: <ul>${r.hidden.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>للنسخة الكاملة استخدم مستخدماً له صلاحيات أوسع.`);
      $("#bk-notes").hidden = !notes.length;
      $("#bk-notes").innerHTML = notes.join("");
      $("#bk-open").hidden = false;
      $("#bk-close").hidden = false;
      $("#bk-close").textContent = "تم";
      $("#bk-open").focus();
      if (!$("#backups-view").hidden) renderBackups();
    } catch (e) {
      $("#dlg-backup").close();
      if (isCancel(e)) toast(e.message); else showError(e);
    } finally {
      jobEnd();
      $("#bk-stop").hidden = true;
    }
  }

  // ---- restore
  function openRestore(db, path = null) {
    S.rs = { db, info: null };
    $("#rs-file").hidden = true;
    $("#rs-running").hidden = true;
    $("#rs-done").hidden = true;
    $("#rs-lead").hidden = false;
    $("#rs-run").hidden = true;
    $("#rs-stop").hidden = true;
    $("#rs-open-db").hidden = true;
    $("#rs-pick").hidden = false;
    $("#rs-pick").textContent = "اختيار ملف النسخة…";
    $("#rs-close").hidden = false;
    $("#rs-close").textContent = "إلغاء";
    $("#dlg-restore").showModal();
    $("#rs-pick").focus();
    if (path) loadRestoreFile(path);
  }

  const SOURCE_LABEL = { lawh: "لوح", mysqldump: "mysqldump أو MySQL Workbench", phpmyadmin: "phpMyAdmin", other: "ملف SQL" };

  async function pickRestoreFile() {
    const path = await guarded(() => call("pick_backup_open", S.rs.db));
    if (path) await loadRestoreFile(path);
  }

  async function loadRestoreFile(path) {
    const info = await guarded(() => call("restore_inspect", path, S.rs.db), "جارٍ فحص الملف…");
    if (!info) return;
    S.rs.info = info;
    $("#rs-file").hidden = false;
    $("#rs-name").textContent = info.file_name;
    $("#rs-size").innerHTML = ltr(fmtSize(info.size));
    const meta = [`<span>المصدر: <b>${esc(SOURCE_LABEL[info.source] || info.source)}</b></span>`];
    if (info.database) meta.push(`<span>من قاعدة: <b>${ltr(info.database)}</b></span>`);
    if (info.created) meta.push(`<span>تاريخ النسخة: <b>${ltr(info.created)}</b></span>`);
    $("#rs-meta").innerHTML = meta.join("");
    const st = $("#rs-status"), ackLine = $("#rs-ack-line");
    $("#rs-ack").checked = false;
    let ack = "";
    if (info.multi) {
      st.className = "banner danger";
      st.textContent = "هذا الملف يحتوي على أكثر من قاعدة بيانات، ولوح يسترجع قاعدة واحدة في كل مرة. استخدم نسخة لقاعدة واحدة.";
    } else if (info.complete === true) {
      st.className = "banner ok";
      st.textContent = "الملف كامل ✓";
    } else if (info.complete === false) {
      st.className = "banner danger";
      st.textContent = "الملف ناقص: لم يكتمل وقت إنشائه أو قُطع بعد ذلك، فقد تنقصه جداول أو بيانات.";
      ack = "أفهم أن الملف ناقص، وأريد استرجاع ما فيه";
    } else {
      st.className = "banner warn";
      st.textContent = "هذا الملف من برنامج لا يضع علامة اكتمال، فلا يمكن التأكد أنه كامل.";
      ack = "أفهم ذلك، وأريد المتابعة";
    }
    ackLine.hidden = !ack;
    $("#rs-ack-text").textContent = ack;
    $("#rs-new").value = info.suggested;
    $("#rs-pick").textContent = "اختيار ملف آخر…";
    $("#rs-run").hidden = !!info.multi;
    updateRestoreRun();
    $("#rs-new").focus();
  }

  function updateRestoreRun() {
    const i = S.rs && S.rs.info;
    $("#rs-run").disabled = !i || i.multi || !$("#rs-new").value.trim() || (!$("#rs-ack-line").hidden && !$("#rs-ack").checked);
  }

  async function runRestore() {
    const { info } = S.rs;
    const name = $("#rs-new").value.trim();
    $("#rs-file").hidden = true;
    $("#rs-lead").hidden = true;
    $("#rs-running").hidden = false;
    $("#rs-run").hidden = true;
    $("#rs-pick").hidden = true;
    $("#rs-close").hidden = true;
    $("#rs-stop").hidden = false;
    $("#rs-stop").disabled = false;
    $("#rs-stop").textContent = "إيقاف";
    setJobBar("#rs-running", 0, "جارٍ إنشاء القاعدة الجديدة…");
    jobStart("restore", "#dlg-restore");
    try {
      const r = await call("restore_run", { path: info.path, name });
      S.rs.done = r;
      $("#rs-running").hidden = true;
      $("#rs-done").hidden = false;
      $("#rs-facts").innerHTML = `<span>القاعدة الجديدة <b>${ltr(r.database)}</b></span><span><b>${fmt(r.tables)}</b> جدول</span><span><b>${fmt(r.rows)}</b> صف</span>`;
      const notes = [];
      const sk = r.skipped || {};
      if (sk.use || sk.database) notes.push("تُخطّيت أوامر في الملف تخص قاعدة البيانات الأصلية (مثل USE)، حتى لا تُمسّ.");
      if (r.warnings) notes.push(`أعطى الخادم ${fmt(r.warnings)} تحذيراً أثناء الاسترجاع، مثل قيمة قُصّت لتناسب عمودها. راجع البيانات المهمة.`);
      $("#rs-notes").hidden = !notes.length;
      $("#rs-notes").innerHTML = notes.map(esc).join("<br>");
      $("#rs-open-db").hidden = false;
      $("#rs-close").hidden = false;
      $("#rs-close").textContent = "تم";
      await refreshTree();
      $("#rs-open-db").focus();
    } catch (e) {
      if (isCancel(e)) { $("#dlg-restore").close(); toast(e.message); }
      else {
        // back to the form so the user can fix the name (e.g. it exists) and try again
        $("#rs-running").hidden = true;
        $("#rs-file").hidden = false;
        $("#rs-lead").hidden = false;
        $("#rs-run").hidden = false;
        $("#rs-pick").hidden = false;
        $("#rs-close").hidden = false;
        showError(e);
      }
    } finally {
      jobEnd();
      $("#rs-stop").hidden = true;
    }
  }

  function openRestoredDb() {
    const name = S.rs && S.rs.done && S.rs.done.database;
    $("#dlg-restore").close();
    const d = name && $(`#tree details[data-db="${CSS.escape(name)}"]`);
    if (d) { d.open = true; d.scrollIntoView({ block: "nearest" }); $("summary", d).focus(); }
  }

  // ---- export every table
  async function exportDatabase(db) {
    const path = await guarded(() => call("pick_save_file", `${db}.xlsx`, "xlsx"));
    if (!path) return;
    $("#job-title").textContent = `تصدير «${db}» إلى Excel`;
    setJobBar("#dlg-job", 0, "جارٍ التحضير…");
    $("#job-stop").disabled = false;
    $("#job-stop").textContent = "إيقاف";
    $("#dlg-job").showModal();
    jobStart("export", "#dlg-job");
    try {
      const r = await call("export_db_run", { db, path });
      $("#dlg-job").close();
      toast(`صُدّر ${fmt(r.tables)} جدول (${fmt(r.rows)} صف) في ${fmt(r.sheets)} ورقة`, "ok",
        { label: "إظهار الملف", run: () => call("show_in_folder", r.path).catch(showError) });
    } catch (e) {
      $("#dlg-job").close();
      if (isCancel(e)) toast(e.message); else showError(e);
    } finally {
      jobEnd();
    }
  }

  // ---- info
  async function openInfo(db) {
    const info = await guarded(() => call("db_info", db), "جارٍ قراءة المعلومات…");
    if (!info) return;
    S.info = { db, info, counting: false };
    $("#info-db").textContent = db;
    $("#info-stats").innerHTML = [
      `<div class="stat"><b>${fmt(info.table_count)}</b>جدول</div>`,
      `<div class="stat"><b>${fmt(info.view_count)}</b>عرض (View)</div>`,
      `<div class="stat"><b>${ltr(fmtSize(info.size))}</b>الحجم على الخادم</div>`,
      `<div class="stat"><b>${ltr(info.charset)}</b>${ltr(info.collation)}</div>`,
    ].join("");
    $("#info-rows").innerHTML = info.tables.length ? info.tables.map((t, i) => `
      <tr><td><b>${esc(t.name)}</b></td><td>${t.is_view ? "عرض (View)" : "جدول"}</td>
        <td class="num" id="info-n-${i}">${t.is_view ? "—" : `${fmt(t.rows)} <span class="approx">تقريباً</span>`}</td>
        <td class="num">${t.is_view ? "—" : fmtSize(t.size)}</td></tr>`).join("")
      : `<tr><td colspan="4" class="muted">لا توجد جداول.</td></tr>`;
    $("#info-count").disabled = !info.table_count;
    $("#dlg-info").showModal();
  }

  async function countExact() {
    const st = S.info;
    if (!st || st.counting) return;
    st.counting = true;
    $("#info-count").disabled = true;
    try {
      for (const [i, t] of st.info.tables.entries()) {
        if (t.is_view) continue;
        if (!$("#dlg-info").open || S.info !== st) return;  // closed: stop counting
        const cell = $(`#info-n-${i}`);
        cell.innerHTML = '<span class="approx">جارٍ العدّ…</span>';
        try {
          cell.textContent = fmt(await call("count_rows", st.db, t.name));
        } catch (e) {
          cell.innerHTML = '<span class="approx">تعذّر العدّ</span>';
        }
      }
      $("#info-hint").textContent = "الأعداد الآن دقيقة.";
    } finally {
      st.counting = false;
    }
  }

  // ------------------------------------------------------------------ backups view (history), backup all, settings
  const KIND_LABEL = { manual: "يدوية", auto: "تلقائية", all: "ضمن «كل القواعد»", other: "من برنامج آخر" };

  async function openBackups(db = "") {
    if (!(await confirmLoseChanges())) return;
    destroyGrid();
    S.table = null;
    markActiveTable();
    showView("backups");
    const sel = $("#bv-db");
    sel.innerHTML = `<option value="">كل القواعد</option>` + S.dbs.map((d) => `<option value="${esc(d)}">${esc(d)}</option>`).join("");
    sel.value = db && S.dbs.includes(db) ? db : "";
    await renderBackups();
  }

  async function renderBackups() {
    const db = $("#bv-db").value;
    const [list, set] = await Promise.all([guarded(() => call("list_backups", db || null)), guarded(() => call("backup_settings"))]);
    if (!list || !set) return;
    $("#bv-conn").textContent = set.connection;
    const auto = $("#bv-auto");
    if (!set.profile_saved) auto.textContent = "النسخ التلقائية غير متاحة لهذا الاتصال لأنه غير محفوظ.";
    else if (!set.auto.dbs.length) auto.textContent = "النسخ التلقائية غير مفعّلة. فعّلها من «الإعدادات».";
    else auto.textContent = `النسخ التلقائية: ${set.auto.every === "weekly" ? "كل أسبوع" : "كل يوم"} لـ ${set.auto.dbs.join("، ")} · يُحتفظ بآخر ${fmt(set.keep)} لكل قاعدة.`;
    $("#bv-rows").innerHTML = list.items.length ? list.items.map((b, i) => {
      const status = b.complete === true ? '<span class="badge">كامل</span>'
        : b.complete === false ? '<span class="badge danger">ناقص</span>' : '<span class="badge muted">غير معروف</span>';
      return `<tr>
        <td><b>${esc(b.database)}</b></td>
        <td class="num">${esc(b.created)}</td>
        <td>${esc(KIND_LABEL[b.kind] || b.kind)}</td>
        <td class="num">${fmtSize(b.size)}</td>
        <td>${status}</td>
        <td class="acts">
          <button type="button" class="link" data-bv="restore" data-i="${i}">استرجاع</button>
          <button type="button" class="link" data-bv="show" data-i="${i}">إظهار</button>
          <button type="button" class="link danger" data-bv="delete" data-i="${i}">حذف</button>
        </td></tr>`;
    }).join("") : `<tr><td colspan="6" class="muted">${db ? `لا توجد نسخ لـ «${esc(db)}» بعد.` : "لا توجد نسخ احتياطية لهذا الاتصال بعد."}</td></tr>`;
    S.bv = list.items;
    $("#bv-hint").innerHTML = `يعرض السجل النسخ الموجودة في ${ltr(pathText(list.folder))}. النسخ التي حفظتها في مكان آخر بنفسك لا تظهر هنا.`;
  }

  async function backupRowAction(act, i) {
    const b = S.bv && S.bv[i];
    if (!b) return;
    if (act === "show") return call("show_in_folder", b.path).catch(showError);
    if (act === "restore") return openRestore(b.database, b.path);
    if (act === "delete") {
      const ok = await confirmDialog({ title: "حذف النسخة الاحتياطية",
        html: `<p>سيُحذف ملف النسخة ${ltr(b.name)} نهائياً من الجهاز. لن تتأثر قاعدة البيانات نفسها.</p>`, ok: "حذف", danger: true });
      if (!ok) return;
      await guarded(() => call("delete_backup", b.path));
      toast("حُذفت النسخة");
      renderBackups();
    }
  }

  // ---- backup all databases
  async function openBackupAll() {
    const t = await guarded(() => call("backup_all_target"));
    if (!t) return;
    S.ba = { done: null };
    $("#ba-dbs").innerHTML = t.databases.map((d) =>
      `<label class="check"><input type="checkbox" value="${esc(d)}" checked> <span>${esc(d)}</span></label>`).join("")
      || '<p class="muted">لا توجد قواعد بيانات.</p>';
    $("#ba-check-all").checked = true;
    $("#ba-folder").textContent = pathText(t.folder);
    $("#ba-setup").hidden = false;
    $("#ba-running").hidden = true;
    $("#ba-done").hidden = true;
    $("#ba-run").hidden = false;
    $("#ba-run").disabled = !t.databases.length;
    $("#ba-stop").hidden = true;
    $("#ba-open").hidden = true;
    $("#ba-close").hidden = false;
    $("#ba-close").textContent = "إلغاء";
    $("#dlg-backup-all").showModal();
    $("#ba-run").focus();
  }

  function baSelected() { return $$("#ba-dbs input:checked").map((x) => x.value); }

  async function runBackupAll() {
    const dbs = baSelected();
    if (!dbs.length) return;
    $("#ba-setup").hidden = true;
    $("#ba-running").hidden = false;
    $("#ba-run").hidden = true;
    $("#ba-close").hidden = true;
    $("#ba-stop").hidden = false;
    $("#ba-stop").disabled = false;
    $("#ba-stop").textContent = "إيقاف";
    setJobBar("#ba-running", 0, "جارٍ التحضير…");
    jobStart("all", "#dlg-backup-all");
    try {
      const r = await call("backup_all_run", { dbs });
      S.ba.done = r;
      $("#ba-running").hidden = true;
      $("#ba-done").hidden = false;
      $("#ba-done-title").textContent = r.failed.length ? `اكتملت النسخة لـ ${fmt(r.items.length)} من ${fmt(dbs.length)} قاعدة` : "اكتملت النسخة لكل القواعد المختارة";
      $("#ba-done-folder").textContent = pathText(r.folder);
      $("#ba-facts").innerHTML = `<span><b>${fmt(r.items.length)}</b> ملف</span><span>الحجم <b>${ltr(fmtSize(r.size))}</b></span>`
        + r.items.map((i) => `<span>${ltr(i.db)}: <b>${fmt(i.rows)}</b> صف</span>`).join("");
      $("#ba-failed").hidden = !r.failed.length;
      $("#ba-failed").innerHTML = r.failed.length ? `تعذّر نسخ: <ul>${r.failed.map((f) => `<li>${ltr(f.db)}: ${esc(f.message)}</li>`).join("")}</ul>` : "";
      const hidden = r.items.filter((i) => i.hidden.length || i.skipped.length);
      $("#ba-notes").hidden = !hidden.length;
      $("#ba-notes").innerHTML = hidden.length ? `بعض العناصر قد لا تكون في النسخة بسبب صلاحيات هذا المستخدم: ${hidden.map((i) => ltr(i.db)).join("، ")}.` : "";
      $("#ba-open").hidden = !r.items.length;
      $("#ba-close").hidden = false;
      $("#ba-close").textContent = "تم";
      if (!$("#backups-view").hidden) renderBackups();
    } catch (e) {
      $("#dlg-backup-all").close();
      if (isCancel(e)) toast(e.message); else showError(e);
    } finally {
      jobEnd();
      $("#ba-stop").hidden = true;
    }
  }

  // ---- settings
  async function openBackupSettings() {
    const s = await guarded(() => call("backup_settings"));
    if (!s) return;
    S.set = { folder: s.folder, def: s.default_folder };
    $("#set-folder").textContent = pathText(s.folder);
    $("#set-folder-default").disabled = s.is_default;
    $("#set-conn").textContent = `(${s.connection})`;
    $("#set-auto-off").hidden = s.profile_saved;
    $("#set-dbs").innerHTML = s.databases.map((d) =>
      `<label class="check"><input type="checkbox" value="${esc(d)}"${s.auto.dbs.includes(d) ? " checked" : ""}${s.profile_saved ? "" : " disabled"}> <span>${esc(d)}</span></label>`).join("");
    $$("input[name=set-every]").forEach((r) => { r.checked = r.value === s.auto.every; r.disabled = !s.profile_saved; });
    $("#set-keep").value = s.keep;
    $("#dlg-backup-settings").showModal();
  }

  async function pickBackupFolder() {
    const f = await guarded(() => call("pick_folder"));
    if (f) { S.set.folder = f; $("#set-folder").textContent = pathText(f); $("#set-folder-default").disabled = f === S.set.def; }
  }

  async function saveBackupSettings() {
    const req = { folder: S.set.folder, keep: $("#set-keep").value };
    if ($("#set-auto-off").hidden) {
      req.auto = { dbs: $$("#set-dbs input:checked").map((x) => x.value), every: $("input[name=set-every]:checked").value };
    }
    const r = await guarded(() => call("save_backup_settings", req));
    if (!r) return;
    $("#dlg-backup-settings").close();
    toast("حُفظت الإعدادات", "ok");
    if (!$("#backups-view").hidden) renderBackups();
  }

  // ---- automatic backups: in the background after connecting (when the close-time one was skipped) ...
  async function runAutoInBackground() {
    $("#auto-chip").hidden = false;
    $("#auto-text").textContent = "نسخة تلقائية…";
    JOB.kind = "auto";
    try {
      const r = await call("auto_backup_run");
      if (r.done.length) toast(`اكتملت النسخ التلقائية (${r.done.map((d) => d.db).join("، ")})`, "ok");
      if (r.failed.length) showError({ info: { message: `تعذّرت النسخة التلقائية لـ: ${r.failed.map((f) => f.db).join("، ")}. ستُعاد المحاولة لاحقاً.`, details: r.failed.map((f) => `${f.db}: ${f.message}`).join("\n") } });
      if (!$("#backups-view").hidden) renderBackups();
    } catch (e) {
      if (!isCancel(e)) toast(`تعذّرت النسخة التلقائية: ${e.message}`);
    } finally {
      if (JOB.kind === "auto") JOB.kind = null;
      $("#auto-chip").hidden = true;
    }
  }

  // ... and when the window is closed (Python keeps the window open and sends this event)
  handlers.close_backup = async ({ dbs }) => {
    closeDbMenu();
    $("#cl-lead").textContent = `يعمل لوح نسخة تلقائية لـ: ${dbs.join("، ")}، ثم يُغلق.`;
    setJobBar("#dlg-closing", 0, "جارٍ التحضير…");
    $("#cl-failed").hidden = true;
    $("#cl-skip").hidden = false;
    $("#cl-skip").disabled = false;
    $("#cl-close").hidden = true;
    $("#dlg-closing").showModal();
    JOB.kind = "close";
    JOB.dialog = "#dlg-closing";
    let r = null;
    try {
      r = await call("auto_backup_run");
    } catch (e) {
      r = { failed: [{ db: "", message: e.message }], cancelled: isCancel(e) };
    }
    jobEnd();
    if (r.failed && r.failed.length && !r.cancelled) {
      $("#cl-failed").hidden = false;
      $("#cl-failed").textContent = `تعذّرت النسخة: ${r.failed.map((f) => (f.db ? `${f.db}: ` : "") + f.message).join(" · ")} ستُعاد المحاولة بعد الاتصال التالي.`;
      $("#cl-skip").hidden = true;
      $("#cl-close").hidden = false;
      $("#cl-close").focus();
      return;
    }
    call("finish_close").catch(() => {});
  };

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
      const more = ev.target.closest(".db-more");
      if (more) {
        ev.preventDefault();  // do not open/close the database
        ev.stopPropagation();
        if (!$("#db-menu").hidden && menuBtn === more) closeDbMenu(); else openDbMenu(more.dataset.db, more);
        return;
      }
      const b = ev.target.closest(".tbl");
      if (b) openTable(b.dataset.db, b.dataset.table);
    });
    $("#tree").addEventListener("contextmenu", (ev) => {
      const sum = ev.target.closest("details.db > summary");
      if (!sum) return;
      ev.preventDefault();
      openDbMenu(sum.parentElement.dataset.db, null, ev.clientX, ev.clientY);
    });
    $("#tree").addEventListener("keydown", (ev) => {
      const more = ev.target.closest(".db-more");
      if (more && (ev.key === "Enter" || ev.key === " ")) { ev.preventDefault(); openDbMenu(more.dataset.db, more); }
    });
    $("#tree").addEventListener("scroll", closeDbMenu);
    $("#db-menu").addEventListener("click", (ev) => { const b = ev.target.closest("button[data-act]"); if (b) dbMenuAction(b.dataset.act); });
    $("#db-menu").addEventListener("keydown", dbMenuKeys);
    document.addEventListener("mousedown", (ev) => { if (!ev.target.closest("#db-menu, .db-more")) closeDbMenu(); });
    window.addEventListener("resize", closeDbMenu);
    window.addEventListener("blur", closeDbMenu);

    $("#bk-change").addEventListener("click", changeBackupPath);
    $("#bk-run").addEventListener("click", runBackup);
    $("#bk-open").addEventListener("click", () => call("show_in_folder", S.bk.done.path).catch(showError));
    $("#rs-pick").addEventListener("click", pickRestoreFile);
    $("#rs-run").addEventListener("click", runRestore);
    $("#rs-new").addEventListener("input", updateRestoreRun);
    $("#rs-ack").addEventListener("change", updateRestoreRun);
    $("#rs-open-db").addEventListener("click", openRestoredDb);
    $("#info-count").addEventListener("click", countExact);
    $("#btn-backups").addEventListener("click", () => openBackups(""));
    $("#btn-backup-all").addEventListener("click", openBackupAll);
    $("#bv-all").addEventListener("click", openBackupAll);
    $("#bv-db").addEventListener("change", renderBackups);
    $("#bv-folder").addEventListener("click", () => guarded(() => call("open_backup_folder", null)));
    $("#bv-settings").addEventListener("click", openBackupSettings);
    $("#bv-restore-file").addEventListener("click", () => openRestore($("#bv-db").value || null));
    $("#bv-rows").addEventListener("click", (ev) => { const b = ev.target.closest("[data-bv]"); if (b) backupRowAction(b.dataset.bv, +b.dataset.i); });
    $("#ba-check-all").addEventListener("change", (ev) => { $$("#ba-dbs input").forEach((x) => { x.checked = ev.target.checked; }); $("#ba-run").disabled = !baSelected().length; });
    $("#ba-dbs").addEventListener("change", () => {
      const all = $$("#ba-dbs input"), on = baSelected().length;
      $("#ba-check-all").checked = on === all.length;
      $("#ba-check-all").indeterminate = on > 0 && on < all.length;
      $("#ba-run").disabled = !on;
    });
    $("#ba-run").addEventListener("click", runBackupAll);
    $("#ba-open").addEventListener("click", () => call("open_backup_folder", S.ba.done.folder).catch(showError));
    $("#set-folder-pick").addEventListener("click", pickBackupFolder);
    $("#set-folder-default").addEventListener("click", () => { S.set.folder = S.set.def; $("#set-folder").textContent = pathText(S.set.def); $("#set-folder-default").disabled = true; });
    $("#set-save").addEventListener("click", saveBackupSettings);
    $("#cl-skip").addEventListener("click", () => {
      $("#cl-skip").disabled = true;
      $("#cl-skip").textContent = "جارٍ الإغلاق…";
      call("skip_close_backup").catch(() => {});  // the backup stops (or never starts), reports "cancelled", the window closes
    });
    $("#cl-close").addEventListener("click", () => call("finish_close").catch(() => {}));
    ["#bk-stop", "#rs-stop", "#job-stop", "#ba-stop"].forEach((sel) => $(sel).addEventListener("click", () => {
      $(sel).disabled = true;
      $(sel).textContent = "جارٍ الإيقاف…";
      call("cancel_job").catch(() => {});
    }));
    ["#dlg-backup", "#dlg-restore", "#dlg-job", "#dlg-backup-all", "#dlg-closing"].forEach((sel) => $(sel).addEventListener("cancel", (ev) => {
      if (JOB.dialog === sel) ev.preventDefault();  // Esc must not hide a running job
    }));
    $("#tree-filter").addEventListener("input", applyTreeFilter);
    $("#btn-sql").addEventListener("click", openSql);

    $("#t-search").addEventListener("input", onSearch);
    $("#btn-refresh").addEventListener("click", async () => { if (await confirmLoseChanges()) reloadGrid(); });
    $("#btn-add").addEventListener("click", addRow);
    $("#btn-del").addEventListener("click", deleteSelected);
    $("#btn-save").addEventListener("click", saveChanges);
    $("#btn-discard").addEventListener("click", discardChanges);
    $("#btn-import").addEventListener("click", () => startImport(null));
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
