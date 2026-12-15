import mysql.connector
from mysql.connector import Error

def connect_to_db(host, user, password, database=None):
    return mysql.connector.connect(
        host=host,
        user=user,
        password=password,
        database=database
    )


def get_databases(host, user, password):
    try:
        connection = connect_to_db(host, user, password)
        cursor = connection.cursor()
        cursor.execute("SHOW DATABASES")
        databases = [db[0] for db in cursor.fetchall()]
        cursor.close()
        connection.close()
        return databases
    except Error as e:
        raise e

def get_tables(host, user, password, database):
    try:
        connection = connect_to_db(host, user, password, database)
        cursor = connection.cursor()
        cursor.execute("SHOW TABLES")
        tables = [table[0] for table in cursor.fetchall()]
        cursor.close()
        connection.close()
        return tables
    except Error as e:
        raise e

def get_table_data(host, user, password, database, table_name):
    try:
        connection = connect_to_db(host, user, password, database)
        cursor = connection.cursor()
        cursor.execute(f"SELECT * FROM `{table_name}`")
        rows = cursor.fetchall()
        columns = [desc[0] for desc in cursor.description]
        cursor.close()
        connection.close()
        return columns, rows
    except Error as e:
        raise e

def delete_table_by_name(host, user, password, database, table_name):
    try:
        connection = connect_to_db(host, user, password, database)
        cursor = connection.cursor()
        cursor.execute(f"DROP TABLE `{table_name}`")
        connection.commit()
        cursor.close()
        connection.close()
    except Error as e:
        raise e

def update_cell_value(host, user, password, database, table, column, value, condition):
    connection = connect_to_db(host, user, password, database)
    cursor = connection.cursor()
    query = f"UPDATE `{table}` SET `{column}` = %s WHERE {condition}"
    cursor.execute(query, (value,))
    connection.commit()
    cursor.close()
    connection.close()

def run_custom_query(host, user, password, database, query):
    connection = connect_to_db(host, user, password, database)
    cursor = connection.cursor()
    cursor.execute(query)
    rows = cursor.fetchall()
    columns = [desc[0] for desc in cursor.description]
    cursor.close()
    connection.close()
    return rows, columns
