from db import choose_driver, connection_string, SQL_SERVER, DB_NAME
try:
    import pyodbc
    print("Installed ODBC drivers:", pyodbc.drivers())
    print("Selected driver:", choose_driver())
    print("Server:", SQL_SERVER)
    print("Target database:", DB_NAME)
    con = pyodbc.connect(connection_string("master"), timeout=10)
    cur = con.cursor()
    cur.execute("SELECT @@SERVERNAME, @@VERSION")
    row = cur.fetchone()
    print("Connection successful.")
    print("SQL Server name:", row[0])
    print("Version:", row[1])
    con.close()
except Exception as e:
    print("Connection failed:")
    print(e)
    raise
