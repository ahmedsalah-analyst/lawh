import pandas as pd
from tkinter import filedialog, messagebox
import time
from db_utils import connect_to_db

def export_to_excel(rows, columns):
    if not rows: return messagebox.showerror("Error", "No data to export.")
    file = filedialog.asksaveasfilename(defaultextension=".xlsx",
        filetypes=[("Excel files", "*.xlsx")])
    if not file: return
    try:
        pd.DataFrame(rows, columns=columns).to_excel(file, index=False)
        messagebox.showinfo("Success", f"Exported to {file}")
    except Exception as e:
        messagebox.showerror("Export Error", str(e))

def import_excel_data(details, table_combobox):
    file = filedialog.askopenfilename(filetypes=[("Excel files", "*.xlsx")])
    if not file: return
    try:
        df = pd.read_excel(file)
    except Exception as e:
        messagebox.showerror("Read Error", str(e)); return
    try:
        conn = connect_to_db(details['host'], details['user'], details['password'], details.get('database'))
        cursor = conn.cursor()
        selected_table = table_combobox.get()
        cursor.execute(f"SHOW COLUMNS FROM `{selected_table}`")
        existing_cols = [col[0] for col in cursor.fetchall()]
        df_cols = list(df.columns)
        if existing_cols != df_cols:
            new_table = f"{selected_table}_imported_{int(time.time())}"
            col_defs = []
            for col in df_cols:
                dtype = "VARCHAR(255)"
                if pd.api.types.is_numeric_dtype(df[col]): dtype = "DOUBLE"
                elif pd.api.types.is_datetime64_any_dtype(df[col]): dtype = "DATETIME"
                col_defs.append(f"`{col}` {dtype}")
            cursor.execute(f"CREATE TABLE `{new_table}` ({', '.join(col_defs)})")
            conn.commit()
            table_combobox.set(new_table)
        else:
            new_table = selected_table
        cols = ", ".join([f"`{col}`" for col in df_cols])
        vals = ", ".join(["%s"] * len(df_cols))
        cursor.executemany(f"INSERT INTO `{new_table}` ({cols}) VALUES ({vals})", df.values.tolist())
        conn.commit()
        messagebox.showinfo("Success", f"Inserted {len(df)} rows into '{new_table}'")
        cursor.close(); conn.close()
    except Exception as e:
        messagebox.showerror("DB Error", str(e))
