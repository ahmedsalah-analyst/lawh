from tkinter import ttk, simpledialog, filedialog, messagebox
import tkinter as tk
from db_utils import connect_to_db, get_databases, get_tables, get_table_data, update_cell_value, run_custom_query
from excel_utils import export_to_excel, import_excel_data

def create_login_window():
    login_win = tk.Tk()
    login_win.title("Login to MySQL")
    login_win.geometry("300x300")
    login_win.resizable(False, False)

    tk.Label(login_win, text="Host:").pack(pady=5)
    host_var = tk.StringVar(value="localhost")
    tk.Entry(login_win, textvariable=host_var).pack(pady=5)

    tk.Label(login_win, text="User:").pack(pady=5)
    user_var = tk.StringVar(value="root")
    tk.Entry(login_win, textvariable=user_var).pack(pady=5)

    tk.Label(login_win, text="Password:").pack(pady=5)
    pass_var = tk.StringVar()
    tk.Entry(login_win, textvariable=pass_var, show='*').pack(pady=5)

    def on_login():
        nonlocal login_win
        details = {
            'host': host_var.get(),
            'user': user_var.get(),
            'password': pass_var.get()
        }
        dbs = get_databases(details["host"], details["user"], details["password"])
        if dbs:
            login_win.destroy()
            create_main_window(details, dbs)
        else:
            messagebox.showerror("Login Failed", "Could not connect to MySQL.")

    tk.Button(login_win, text="Login", command=on_login).pack(pady=10)
    login_win.mainloop()

def create_main_window(mysql_conn_details, dbs):
    window = tk.Tk()
    window.title("MySQL Table Explorer")
    window.geometry("1000x600")

    style = ttk.Style(window)
    style.theme_use("clam")
    style.configure("Treeview.Heading", background="#333", foreground="white", font=('Arial', 10, 'bold'))
    style.configure("Treeview", font=('Arial', 10), rowheight=25)
    style.map("Treeview", background=[('selected', '#0d6efd')])

    current_rows, current_columns = [], []

    row_limit_var = tk.StringVar(value="10")

    def on_database_selected(event):
        mysql_conn_details['database'] = database_combobox.get()
        tables = get_tables(mysql_conn_details['host'], mysql_conn_details['user'], mysql_conn_details['password'], mysql_conn_details['database'])
        table_combobox['values'] = tables
        if tables:
            table_combobox.current(0)
            table_combobox.config(state='readonly')

    def on_table_selected(event=None):
        nonlocal current_rows, current_columns
        table = table_combobox.get()
        limit = row_limit_var.get()
        cols, rows = get_table_data(mysql_conn_details['host'], mysql_conn_details['user'], mysql_conn_details['password'], mysql_conn_details['database'], table)
        current_rows, current_columns = rows, cols
        treeview.delete(*treeview.get_children())
        treeview["columns"] = cols
        treeview["show"] = "headings"
        for col in cols:
            treeview.heading(col, text=col)
            treeview.column(col, width=120)
        for i, row in enumerate(rows):
            tag = 'odd' if i % 2 == 0 else 'even'
            treeview.insert("", "end", values=row, tags=(tag,))

    def filter_rows(event):
        val = search_var.get().lower()
        treeview.delete(*treeview.get_children())
        for i, row in enumerate(current_rows):
            if any(val in str(cell).lower() for cell in row):
                tag = 'odd' if i % 2 == 0 else 'even'
                treeview.insert("", "end", values=row, tags=(tag,))

    def run_query_window():
        top = tk.Toplevel(window)
        top.title("Run SQL Query")
        txt = tk.Text(top, height=10)
        txt.pack(fill='both', expand=True)
        def execute():
            q = txt.get("1.0", "end").strip()
            if not q: return
            rows, cols = run_custom_query(mysql_conn_details['host'], mysql_conn_details['user'], mysql_conn_details['password'], mysql_conn_details['database'], q)
            if not rows: return
            treeview.delete(*treeview.get_children())
            treeview["columns"] = cols
            treeview["show"] = "headings"
            for col in cols:
                treeview.heading(col, text=col)
                treeview.column(col, width=120)
            for i, row in enumerate(rows):
                tag = 'odd' if i % 2 == 0 else 'even'
                treeview.insert("", "end", values=row, tags=(tag,))
        tk.Button(top, text="Run", command=execute).pack()

    def on_cell_edit(event):
        item = treeview.focus()
        col = treeview.identify_column(event.x)
        row_index = treeview.index(item)
        col_index = int(col[1:]) - 1
        column_name = current_columns[col_index]
        old_value = treeview.item(item)['values'][col_index]
        new_value = simpledialog.askstring("Edit Cell", f"Edit value for {column_name}:", initialvalue=old_value)
        if new_value is not None:
            pk_column = current_columns[0]
            pk_value = treeview.item(item)['values'][0]
            condition = f"`{pk_column}` = '{pk_value}'"
            if update_cell_value(mysql_conn_details['host'], mysql_conn_details['user'], mysql_conn_details['password'], mysql_conn_details['database'], table_combobox.get(), column_name, new_value, condition):
                treeview.set(item, column=column_name, value=new_value)

    top_frame = ttk.Frame(window)
    top_frame.pack(pady=10, fill='x')

    database_combobox = ttk.Combobox(top_frame, values=dbs, width=30)
    database_combobox.pack(side='left', padx=5)
    database_combobox.bind("<<ComboboxSelected>>", on_database_selected)

    table_combobox = ttk.Combobox(top_frame, state='disabled', width=30)
    table_combobox.pack(side='left', padx=5)
    table_combobox.bind("<<ComboboxSelected>>", on_table_selected)

    ttk.Button(top_frame, text="Export", command=lambda: export_to_excel(current_rows, current_columns)).pack(side='left', padx=5)
    ttk.Button(top_frame, text="Import", command=lambda: import_excel_data(mysql_conn_details, table_combobox)).pack(side='left', padx=5)
    ttk.Button(top_frame, text="SQL Query", command=run_query_window).pack(side='left', padx=5)

    search_var = tk.StringVar()
    search_entry = ttk.Entry(window, textvariable=search_var)
    search_entry.pack(fill='x', padx=10, pady=5)
    search_entry.bind("<KeyRelease>", filter_rows)

    treeview = ttk.Treeview(window)
    treeview.pack(expand=True, fill='both', padx=10, pady=5)
    treeview.bind("<Double-1>", on_cell_edit)
    vsb = ttk.Scrollbar(window, orient="vertical", command=treeview.yview)
    treeview.configure(yscrollcommand=vsb.set)
    vsb.pack(side="right", fill="y")
    treeview.tag_configure('odd', background='#fff')
    treeview.tag_configure('even', background='#eef')

    window.mainloop()

if __name__ == "__main__":
    create_login_window()