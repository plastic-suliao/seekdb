import contextlib,sqlite3,threading
from pathlib import Path

class Database:
 def __init__(self,directory,backend='sqlite',seekdb_client=None):
  self.directory=Path(directory);self.directory.mkdir(parents=True,exist_ok=True)
  self.lock=threading.RLock();self.backend=backend
  if backend=='sqlite':
   self.conn=sqlite3.connect(self.directory/'library.sqlite3',check_same_thread=False,isolation_level=None,timeout=20)
   self.conn.execute('PRAGMA foreign_keys=ON');self.conn.execute('PRAGMA journal_mode=WAL')
  else:
   from seekdb_sql import open_sql
   self.conn=open_sql(seekdb_client)
 def execute(self,sql,params=()):
  if self.backend=='seekdb':sql=sql.replace('?', '%s')
  c=self.conn.cursor()
  try:
   if params:c.execute(sql,tuple(params))
   else:c.execute(sql)
   return c
  except BaseException:c.close();raise
 def rows(self,sql,params=()):
  with self.lock:
   c=self.execute(sql,params);names=[x[0] for x in c.description] if c.description else []
   data=[dict(zip(names,row)) for row in c.fetchall()] if names else [];c.close();return data
 def one(self,sql,params=()):
  r=self.rows(sql,params);return r[0] if r else None
 def run(self,sql,params=()):
  with self.lock:
   c=self.execute(sql,params);count=c.rowcount;c.close();return count
 @contextlib.contextmanager
 def transaction(self):
  with self.lock:
   if self.backend=='seekdb':self.run('SET TRANSACTION ISOLATION LEVEL SERIALIZABLE')
   self.run('BEGIN IMMEDIATE' if self.backend=='sqlite' else 'START TRANSACTION')
   try:yield;self.conn.commit()
   except BaseException:self.conn.rollback();raise
 def initialize(self):
  sql=(Path(__file__).parent/'sql/schema.sql').read_text(encoding='utf-8')
  with self.lock:
   for s in sql.split(';'):
    if s.strip():
     
     
     if self.backend=='seekdb' and s.strip().startswith('CREATE TABLE IF NOT EXISTS '):
      table=s.strip().split()[5]
      if self.one('SELECT table_name FROM information_schema.tables WHERE table_schema=? AND table_name=?',('smart_library',table)):continue
     if s.strip().startswith('CREATE INDEX '):
      if self.backend=='seekdb':
       name=s.strip().split()[2]
       if self.one('SELECT index_name FROM information_schema.statistics WHERE table_schema=? AND index_name=?',('smart_library',name)):continue
      else:s=s.replace('CREATE INDEX ','CREATE INDEX IF NOT EXISTS ',1)
     self.run(s)
 def close(self):self.conn.close()
