"""UI smoke test: drives the real Lawh window against a throwaway mysqld and saves screenshots.

Isolation: LAWH_HOME -> a temp folder, keyring -> in-memory, mysqld -> temp datadir + free port,
native file dialogs -> fixed paths. Nothing touches the real MySQL service or Credential Manager.
Run:  python tools/smoke_ui.py      (prints a JSON summary and the screenshots folder)
"""
import os, sys, time, socket, subprocess, json, tempfile, shutil
from pathlib import Path

HERE = Path(tempfile.mkdtemp(prefix="lawh-ui-"))
PROJECT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT))
os.environ["LAWH_HOME"] = str(HERE / "lawh_home")
OUT = HERE / "shots"; OUT.mkdir(exist_ok=True)

import keyring
sys.path.insert(0, str(PROJECT / "tests"))
from conftest import MemoryKeyring
keyring.set_keyring(MemoryKeyring())

import pymysql, webview
from PIL import ImageGrab

MYSQLD = os.environ.get("LAWH_MYSQLD", r"C:\Program Files\MySQL\MySQL Server 8.0\bin\mysqld.exe")
base = Path(tempfile.mkdtemp(prefix="lawh-smoke-"))
subprocess.run([MYSQLD, "--no-defaults", "--initialize-insecure", f"--datadir={base/'d'}"], check=True, capture_output=True)
s = socket.socket(); s.bind(("127.0.0.1", 0)); PORT = s.getsockname()[1]; s.close()
proc = subprocess.Popen([MYSQLD, "--no-defaults", f"--datadir={base/'d'}", f"--port={PORT}", "--bind-address=127.0.0.1", "--mysqlx=OFF"],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
for _ in range(120):
    try:
        root = pymysql.connect(host="127.0.0.1", port=PORT, user="root", autocommit=True); break
    except Exception: time.sleep(0.5)
cur = root.cursor()
cur.execute("CREATE DATABASE shop CHARACTER SET utf8mb4"); cur.execute("CREATE DATABASE hr CHARACTER SET utf8mb4")
cur.execute("USE shop")
cur.execute("CREATE TABLE customers (id INT AUTO_INCREMENT PRIMARY KEY, name VARCHAR(80) NOT NULL, phone VARCHAR(20), city VARCHAR(40), balance DECIMAL(10,2), joined DATE)")
names = ["أحمد علي", "سارة محمود", "محمد حسن", "منى إبراهيم", "Omar Khaled", "ياسمين فؤاد", "خالد سعيد", "نور الدين"]
cities = ["القاهرة", "الإسكندرية", "الجيزة", "المنصورة", None]
cur.executemany("INSERT INTO customers (name, phone, city, balance, joined) VALUES (%s,%s,%s,%s,%s)",
                [(names[i % 8] + (f" {i}" if i >= 8 else ""), f"010{i:08d}", cities[i % 5], round(i * 37.5, 2), f"2025-{1 + i % 12:02d}-{1 + i % 27:02d}") for i in range(237)])
cur.execute("CREATE TABLE orders (order_id INT PRIMARY KEY, customer_id INT, total DECIMAL(10,2), status ENUM('جديد','مدفوع','ملغي'))")
cur.execute("CREATE TABLE log_no_key (msg TEXT, at DATETIME)")
cur.execute("INSERT INTO log_no_key VALUES ('بدأ التشغيل', NOW())")
cur.execute("USE hr"); cur.execute("CREATE TABLE `الموظفين` (`الرقم` INT PRIMARY KEY, `الاسم` VARCHAR(50))")

from lawh.app.api import Api
from lawh.app.main import UI_DIR
from lawh.logging_setup import setup_logging
setup_logging()
results = {}

# replace native file pickers (cannot be clicked by a script) with fixed paths
from openpyxl import Workbook
wb = Workbook(); ws = wb.active
for r in [["Name", "Phone", "City", "Notes"], ["عميل مستورد 1", "0111", "أسيوط", "x"], ["عميل مستورد 2", "0122", None, "y"]]:
    ws.append(r)
XLSX = HERE / "import_sample.xlsx"; wb.save(XLSX)
EXPORT = HERE / "export_out.xlsx"
EXPORT.unlink(missing_ok=True)
class SmokeApi(Api):
    def pick_open_file(self):
        return {"ok": True, "data": str(XLSX)}

    def pick_save_file(self, name, fmt):
        return {"ok": True, "data": str(EXPORT)}

    closed = []

    def finish_close(self):  # record instead of closing the test window
        self.closed.append(True)
        return {"ok": True, "data": None}

    def pick_backup_open(self, db=None):
        from lawh import backup_paths
        files = sorted(backup_paths.backup_root().rglob("*.sql"), key=lambda f: f.stat().st_mtime)
        return {"ok": True, "data": str(files[-1]) if files else None}

api = SmokeApi()
window = webview.create_window("لوح", url=str(UI_DIR / "index.html"), js_api=api, width=1280, height=800, x=40, y=40,
                               min_size=(960, 600), background_color="#F6F8F8", on_top=True, text_select=True)
api._attach(window)

def shot(name):
    time.sleep(0.6)
    hwnd = window.native.Handle.ToInt32() if hasattr(window.native, "Handle") else None
    import ctypes
    from ctypes import wintypes
    r = wintypes.RECT()
    ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(r))
    ImageGrab.grab(bbox=(r.left, r.top, r.right, r.bottom)).save(OUT / f"{name}.png")

def js(code):
    return window.evaluate_js(code)

def wait_for(expr, timeout=10):
    end = time.time() + timeout
    while time.time() < end:
        if js(expr): return True
        time.sleep(0.2)
    results.setdefault("timeouts", []).append(expr)
    return False

def drive():
    try:
        import ctypes
        ctypes.windll.user32.SetProcessDPIAware()
        window.events.loaded.wait(15)
        wait_for("!!document.querySelector('#saved-empty')")
        time.sleep(1.0)
        shot("1_connect")
        js(f"""document.querySelector('#f-name').value='خادم التجربة';
               document.querySelector('#f-host').value='127.0.0.1';
               document.querySelector('#f-port').value='{PORT}';
               document.querySelector('#f-user').value='root';
               document.querySelector('#f-remember').checked=false;
               document.querySelector('#btn-test').click();""")
        wait_for("document.querySelector('#connect-status').classList.contains('ok') || document.querySelector('#connect-status').classList.contains('err')")
        results["test_status"] = js("document.querySelector('#connect-status').textContent")
        shot("2_connect_tested")
        js("document.querySelector('#btn-connect').click()")
        wait_for("!document.querySelector('#app-view').hidden")
        js("document.querySelector('#tree details[data-db=\"shop\"]').open = true")
        wait_for("!!document.querySelector('#tree .tbl[data-table=\"customers\"]')")
        js("document.querySelector('#tree .tbl[data-table=\"customers\"]').click()")
        wait_for("document.querySelectorAll('#grid .tabulator-row').length > 5")
        results["count_label"] = js("document.querySelector('#t-count').textContent")
        results["rows_on_page"] = js("document.querySelectorAll('#grid .tabulator-row').length")
        shot("3_table")
        # edit a cell: dblclick the city cell of the first row, type, Enter
        js("""const c=document.querySelectorAll('#grid .tabulator-row')[0].querySelector('.tabulator-cell[tabulator-field="c3"]');
              c.dispatchEvent(new MouseEvent('dblclick',{bubbles:true}));""")
        time.sleep(0.4)
        js("""const i=document.querySelector('#grid .tabulator-editing input');
              if(i){ i.value='أسوان'; i.dispatchEvent(new Event('input',{bubbles:true}));
                     i.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',keyCode:13,bubbles:true})); }""")
        time.sleep(0.4)
        js("document.querySelector('#btn-add').click()")
        time.sleep(0.6)
        js("document.activeElement && document.activeElement.blur()")
        results["pending_text"] = js("document.querySelector('#pending').hidden ? 'hidden' : document.querySelector('#pending-text').textContent")
        shot("4_pending")
        js("document.querySelector('#btn-discard').click()")
        time.sleep(0.8)
        # search
        js("const s=document.querySelector('#t-search'); s.value='سارة'; s.dispatchEvent(new Event('input',{bubbles:true}));")
        time.sleep(1.2)
        results["search_count"] = js("document.querySelector('#t-count').textContent")
        shot("5_search")
        js("const s=document.querySelector('#t-search'); s.value=''; s.dispatchEvent(new Event('input',{bubbles:true}));")
        time.sleep(1.0)
        # import (append, mapping by name; 'Notes' has no matching column -> skipped)
        js("document.querySelector('#btn-import').click()")
        wait_for("document.querySelector('#dlg-import').open")
        time.sleep(0.4)
        shot("11_import")
        js("document.querySelector('#imp-run').click()")
        wait_for("!document.querySelector('#dlg-import').open", 20)
        time.sleep(0.8)
        results["import_toast"] = js("Array.from(document.querySelectorAll('.toast')).map(t=>t.textContent).join(' | ')")
        results["count_after_import"] = js("document.querySelector('#t-count').textContent")
        # export to xlsx
        js("document.querySelector('#btn-export').click()")
        wait_for("document.querySelector('#dlg-export').open")
        js("document.querySelector('#exp-run').click()")
        wait_for("!document.querySelector('#dlg-export').open", 20)
        time.sleep(0.6)
        results["export_file_exists"] = EXPORT.exists()
        shot("12_after_export")
        # read-only table
        js("document.querySelector('#tree .tbl[data-table=\"log_no_key\"]').click()")
        wait_for("!document.querySelector('#t-readonly').hidden")
        shot("6_readonly")
        # export dialog
        js("document.querySelector('#btn-export').click()")
        time.sleep(0.5)
        shot("7_export_dialog")
        js("document.querySelector('#dlg-export').close()")
        # SQL
        js("document.querySelector('#btn-sql').click()")
        wait_for("!document.querySelector('#sql-view').hidden")
        js("""document.querySelector('#sql-db').value='shop'; document.querySelector('#sql-db').dispatchEvent(new Event('change'));""")
        time.sleep(0.4)
        js("""document.querySelector('#sql-text').value="SELECT city, COUNT(*) AS n, SUM(balance) AS total FROM customers GROUP BY city;\\nUPDATE customers SET city='طنطا' WHERE id=2;";
              document.querySelector('#btn-run').click();""")
        wait_for("document.querySelectorAll('#sql-results .result').length >= 2")
        shot("8_sql")
        js("""document.querySelector('#sql-text').value='DELETE FROM orders'; document.querySelector('#btn-run').click();""")
        wait_for("document.querySelector('#dlg-confirm').open")
        shot("9_sql_confirm")
        js("document.querySelector('#confirm-cancel').click()")
        time.sleep(0.8)
        # error dialog: syntax error
        js("""document.querySelector('#sql-text').value='SELEC 1'; document.querySelector('#btn-run').click();""")
        wait_for("document.querySelector('#dlg-error').open")
        js("document.querySelector('#error-details-box').open = true")
        shot("10_error")
        js("document.querySelector('#dlg-error').close()")
        # ---- database ⋮ menu: backup, restore, info, export
        js("document.querySelector('#dlg-error').open && document.querySelector('#dlg-error').close()")
        shot("13_tree_dots")
        js("document.querySelector('#tree .db-more[data-db=\"shop\"]').click()")
        wait_for("!document.querySelector('#db-menu').hidden")
        shot("14_menu")
        js("document.querySelector('#db-menu [data-act=backup]').click()")
        wait_for("document.querySelector('#dlg-backup').open")
        shot("15_backup_dialog")
        js("document.querySelector('#bk-run').click()")
        wait_for("!document.querySelector('#bk-done').hidden", 30)
        results["backup_path"] = js("document.querySelector('#bk-done-path').textContent.replace(/[\\u2068\\u2069]/g, '')")
        results["backup_facts"] = js("document.querySelector('#bk-facts').textContent")
        results["backup_exists"] = Path(results["backup_path"] or "x").exists()
        shot("16_backup_done")
        js("document.querySelector('#bk-close').click()")
        time.sleep(0.4)
        js("document.querySelector('#tree .db-more[data-db=\"shop\"]').click()")
        js("document.querySelector('#db-menu [data-act=restore]').click()")
        wait_for("document.querySelector('#dlg-restore').open")
        shot("17_restore_dialog")
        js("document.querySelector('#rs-pick').click()")
        wait_for("!document.querySelector('#rs-file').hidden", 15)
        results["restore_suggested"] = js("document.querySelector('#rs-new').value")
        results["restore_status"] = js("document.querySelector('#rs-status').textContent")
        shot("18_restore_ready")
        js("document.querySelector('#rs-run').click()")
        wait_for("!document.querySelector('#rs-done').hidden", 30)
        results["restore_facts"] = js("document.querySelector('#rs-facts').textContent")
        shot("19_restore_done")
        js("document.querySelector('#rs-open-db').click()")
        time.sleep(0.8)
        results["restored_in_tree"] = js("!!document.querySelector('#tree details[data-db=\"shop_restored\"]')")
        cur.execute("SELECT COUNT(*) FROM shop_restored.customers")
        results["restored_customers"] = cur.fetchone()[0]
        shot("20_restored_tree")
        # same name again -> refused, nothing overwritten
        js("document.querySelector('#tree .db-more[data-db=\"shop\"]').click()")
        js("document.querySelector('#db-menu [data-act=restore]').click()")
        wait_for("document.querySelector('#dlg-restore').open")
        js("document.querySelector('#rs-pick').click()")
        wait_for("!document.querySelector('#rs-file').hidden", 15)
        results["restore_suggested_2"] = js("document.querySelector('#rs-new').value")
        js("const n=document.querySelector('#rs-new'); n.value='shop'; n.dispatchEvent(new Event('input'));")
        js("document.querySelector('#rs-run').click()")
        wait_for("document.querySelector('#dlg-error').open", 15)
        results["restore_exists_error"] = js("document.querySelector('#error-message').textContent")
        shot("21_restore_name_taken")
        js("document.querySelector('#dlg-error').close(); document.querySelector('#dlg-restore').close();")
        # info + exact count
        js("document.querySelector('#tree .db-more[data-db=\"shop\"]').click()")
        js("document.querySelector('#db-menu [data-act=info]').click()")
        wait_for("document.querySelector('#dlg-info').open")
        shot("22_info")
        js("document.querySelector('#info-count').click()")
        wait_for("document.querySelector('#info-hint').textContent.includes('دقيقة')", 15)
        results["info_rows"] = js("Array.from(document.querySelectorAll('#info-rows tr')).map(r=>r.textContent.replace(/\s+/g,' ').trim()).join(' | ')")
        shot("23_info_exact")
        js("document.querySelector('#dlg-info').close()")
        # export every table
        EXPORT.unlink(missing_ok=True)
        js("document.querySelector('#tree .db-more[data-db=\"shop\"]').click()")
        js("document.querySelector('#db-menu [data-act=export]').click()")
        wait_for("!document.querySelector('#dlg-job').open && document.querySelectorAll('.toast').length > 0", 30)
        time.sleep(0.5)
        from openpyxl import load_workbook
        results["export_db_sheets"] = load_workbook(EXPORT).sheetnames if EXPORT.exists() else None
        # right-click menu
        js("""const s=document.querySelector('#tree details[data-db="hr"] > summary'); const r=s.getBoundingClientRect();
              s.dispatchEvent(new MouseEvent('contextmenu',{bubbles:true,cancelable:true,clientX:r.right-30,clientY:r.top+10}));""")
        wait_for("!document.querySelector('#db-menu').hidden")
        results["context_menu_db"] = js("document.querySelector('#db-menu-name').textContent")
        shot("24_context_menu")
        js("document.activeElement.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true}))")
        time.sleep(0.3)
        results["menu_closed_by_esc"] = js("document.querySelector('#db-menu').hidden")
        # ---- م2: backups view, backup all, settings, close-time automatic backup
        js("document.querySelector('#btn-backups').click()")
        wait_for("!document.querySelector('#backups-view').hidden && document.querySelectorAll('#bv-rows tr').length > 0")
        time.sleep(0.4)
        results["history_rows_before"] = js("document.querySelectorAll('#bv-rows [data-bv=restore]').length")
        js("document.querySelector('#bv-all').click()")
        wait_for("document.querySelector('#dlg-backup-all').open")
        results["backup_all_dbs"] = js("Array.from(document.querySelectorAll('#ba-dbs input')).map(x=>x.value).join(',')")
        shot("25_backup_all")
        js("document.querySelector('#ba-run').click()")
        wait_for("!document.querySelector('#ba-done').hidden", 40)
        results["backup_all_title"] = js("document.querySelector('#ba-done-title').textContent")
        results["backup_all_folder"] = js("document.querySelector('#ba-done-folder').textContent.replace(/[\\u2068\\u2069]/g, '')")
        shot("26_backup_all_done")
        js("document.querySelector('#ba-close').click()")
        wait_for("document.querySelectorAll('#bv-rows [data-bv=restore]').length > %d" % results["history_rows_before"], 10)
        results["history_kinds"] = js("Array.from(document.querySelectorAll('#bv-rows tr')).map(r=>r.children[2].textContent).join(',')")
        shot("27_backups_view")
        # filter by database
        js("const s=document.querySelector('#bv-db'); s.value='shop'; s.dispatchEvent(new Event('change'));")
        time.sleep(0.8)
        results["history_shop_only"] = js("Array.from(document.querySelectorAll('#bv-rows tr')).every(r=>r.children[0].textContent==='shop')")
        js("const s=document.querySelector('#bv-db'); s.value=''; s.dispatchEvent(new Event('change'));")
        # settings (the smoke connection is not saved, so pretend it is for the automatic part)
        api._profile_id = "smoke-profile"
        cur.execute("CREATE DATABASE sales CHARACTER SET utf8mb4")
        cur.execute("CREATE TABLE sales.invoices (id INT PRIMARY KEY, total DECIMAL(10,2), note VARCHAR(100))")
        cur.executemany("INSERT INTO sales.invoices VALUES (%s,%s,%s)", [(i, i * 1.5, f"فاتورة {i}") for i in range(1, 3001)])
        js("window.__refresh = true")
        js("document.querySelector('#tree .db-more[data-db=\"shop\"]').click()")
        js("document.querySelector('#db-menu [data-act=refresh]').click()")
        time.sleep(1.0)
        js("document.querySelector('#bv-settings').click()")
        wait_for("document.querySelector('#dlg-backup-settings').open")
        time.sleep(0.3)
        js("""const c=document.querySelector('#set-dbs input[value="sales"]'); if (c) c.checked = true;
              document.querySelector('#set-keep').value = 3;""")
        results["settings_has_sales"] = js("!!document.querySelector('#set-dbs input[value=\"sales\"]')")
        shot("28_settings")
        js("document.querySelector('#set-save').click()")
        wait_for("!document.querySelector('#dlg-backup-settings').open", 10)
        time.sleep(0.6)
        results["auto_banner"] = js("document.querySelector('#bv-auto').textContent")
        results["due_now"] = api.due_backups()
        # the window's X: Python sends close_backup, the page backs up and then calls finish_close
        api._emit("close_backup", {"dbs": results["due_now"]})
        wait_for("document.querySelector('#dlg-closing').open", 10)
        shot("29_closing_backup")
        end = time.time() + 30
        while time.time() < end and not api.closed:
            time.sleep(0.2)
        results["close_finished"] = bool(api.closed)
        from lawh import backup_paths
        results["sales_auto_backups"] = [b.kind for b in backup_paths.list_backups(api._label, "sales")]
        results["due_after_close"] = api.due_backups()
        js("document.querySelector('#dlg-closing').open && document.querySelector('#dlg-closing').close()")
        results["js_errors"] = (HERE / "lawh_home" / "logs" / "lawh.log").read_text(encoding="utf-8").count("ui error")
    except Exception:
        import traceback; results["driver_error"] = traceback.format_exc()
    finally:
        time.sleep(0.3)
        window.destroy()

webview.start(drive, private_mode=True)
try:
    root.cursor().execute("SHUTDOWN")
except Exception: pass
proc.wait(timeout=60)
shutil.rmtree(base, ignore_errors=True)
sys.stdout.reconfigure(encoding="utf-8")
results["screenshots"] = str(OUT)
print(json.dumps(results, ensure_ascii=False, indent=1))
