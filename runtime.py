import os
from pathlib import Path
from database import Database
from service import Library
from seed import seed

def create_runtime(data_dir=None,backend='seekdb',vectors=True):
 data_dir=Path(data_dir or os.environ.get('LIBRARY_DATA_DIR',str(Path.home()/'seekdb-labs/library-system-data')))
 data_dir.mkdir(parents=True,exist_ok=True);client=None;admin=None
 if backend=='seekdb' or vectors:
  import pyseekdb
  admin=pyseekdb.AdminClient(path=str(data_dir/'seekdb'))
  if not any(d.name=='smart_library' for d in admin.list_databases()):admin.create_database('smart_library')
  client=pyseekdb.Client(path=str(data_dir/'seekdb'),database='smart_library')
 db=Database(data_dir,backend,client);db.initialize()
 from migrations import upgrade_schema,upgrade_data,upgrade_catalog_scope,upgrade_search_catalog
 upgrade_schema(db);lib=Library(db);seed(lib);upgrade_data(lib);upgrade_catalog_scope(lib);upgrade_search_catalog(lib)
 engine=None
 if vectors:
  from semantic import Semantic
  engine=Semantic(lib,client)
 
 lib._seekdb_refs=(admin,client)
 return lib,engine
