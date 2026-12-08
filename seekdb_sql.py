def open_sql(client):
 import pylibseekdb,pymysql
 
 
 client._server.get_raw_connection()
 options=dict(pylibseekdb.connection_options())
 options.update(database='smart_library',autocommit=True,charset='utf8mb4')
 return pymysql.connect(**options)
