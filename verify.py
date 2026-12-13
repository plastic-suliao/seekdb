import argparse,json,sys,tempfile,traceback,unittest,threading,time
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from runtime import create_runtime
from service import Problem,uid
from server import Application,QUERIES
from retrieval import accepts,interpret,Relevance

LIB=None;ENGINE=None
class Acceptance(unittest.TestCase):
 def setUp(self):
  self.lib=LIB;self.admin=LIB.login('admin','123456');self.reader=LIB.login('reader','123456')
 def new_reader(self,limit=5):
  u='test_'+uid()[:12];r=self.lib.save_reader(self.admin,{'username':u,'password':'Test@12345','name':'验收读者','reader_no':u,'phone':'','borrow_limit':limit,'valid_until':(self.lib.today()+timedelta(days=300)).isoformat(),'status':'active','enabled':1})
  return r['id']
 def new_book(self,count=2,public=1):
  return self.lib.save_book(self.admin,{'isbn':'TEST-'+uid(),'title':'验收测试图书','authors':['测试作者'],'category_name':'验收分类','summary':'数据库事务、权限、并发和图书借还完整性测试资料。','topics':'事务 并发','price_cents':5000,'is_public':public,'total_copies':count,'location':'测试架'})
 def fails(self,fn,status=409):
  with self.assertRaises(Problem) as e:fn()
  self.assertEqual(e.exception.status,status)
 def test_01_login_and_hash(self):
  self.assertEqual(self.admin['role'],'admin');self.fails(lambda:self.lib.login('admin','wrong'),401)
  self.assertNotIn('password_hash',self.admin)
 def test_02_reader_private_visibility(self):
  private=self.new_book(public=0)
  self.assertNotIn(private['id'],[b['id'] for b in self.lib.catalog(self.reader)])
  self.fails(lambda:self.lib.book_detail(self.reader,private['id']),404)
 def test_03_role_enforcement(self):
  self.fails(lambda:self.lib.readers(self.reader),403);self.fails(lambda:self.lib.stats(self.reader),403)
  self.fails(lambda:self.lib.borrow(self.reader,{}),403);self.fails(lambda:self.lib.delete_book(self.reader,'missing'),403)
 def test_04_record_isolation(self):
  r2=self.lib.login('reader2','123456');r1ids={l['id'] for l in self.lib.loans(self.reader)};r2ids={l['id'] for l in self.lib.loans(r2)}
  self.assertFalse(r1ids&r2ids)
  app=Application(self.lib,ENGINE);self.assertEqual(app.dispatch('GET','/api/loans',{'reader_id':r2['reader_id']},{},self.reader)['items'],self.lib.loans(self.reader))
 def test_05_book_crud_and_authors(self):
  b=self.new_book();b.update(title='修改后的馆藏',authors=['作者甲','作者乙'],total_copies=3,location='新书架')
  saved=self.lib.save_book(self.admin,b,b['id']);self.assertEqual(saved['total_copies'],3);self.assertEqual(len(saved['authors']),2)
  self.assertTrue(any(x['id']==b['id'] for x in self.lib.catalog(self.admin,'作者甲')))
  self.lib.delete_book(self.admin,b['id']);self.fails(lambda:self.lib.book_detail(self.admin,b['id']),404)
 def test_06_duplicate_isbn_and_invalid_input(self):
  b=self.new_book();self.fails(lambda:self.lib.save_book(self.admin,b),409)
  b.update(total_copies=-1);self.fails(lambda:self.lib.save_book(self.admin,b,b['id']),400)
 def test_07_normal_borrow_return(self):
  b=self.new_book();r=self.new_reader();l=self.lib.borrow(self.admin,{'book_id':b['id'],'reader_id':r})
  self.assertEqual(self.lib.book_detail(self.admin,b['id'])['available'],1)
  self.lib.return_loan(self.admin,l['id'],{'condition':'normal'});self.assertEqual(self.lib.book_detail(self.admin,b['id'])['available'],2)
 def test_08_duplicate_borrow(self):
  b=self.new_book();r=self.new_reader();self.lib.borrow(self.admin,{'book_id':b['id'],'reader_id':r})
  self.fails(lambda:self.lib.borrow(self.admin,{'book_id':b['id'],'reader_id':r}))
 def test_09_no_stock(self):
  b=self.new_book(count=0);r=self.new_reader();self.fails(lambda:self.lib.borrow(self.admin,{'book_id':b['id'],'reader_id':r}))
 def test_10_borrow_limit(self):
  r=self.new_reader(limit=1);a=self.new_book();b=self.new_book();self.lib.borrow(self.admin,{'book_id':a['id'],'reader_id':r})
  self.fails(lambda:self.lib.borrow(self.admin,{'book_id':b['id'],'reader_id':r}))
 def test_11_suspended_expired(self):
  b=self.new_book()
  for r in self.lib.readers(self.admin):
   if r['username'] in ('paused','expired'):self.fails(lambda:self.lib.borrow(self.admin,{'book_id':b['id'],'reader_id':r['id']}))
 def test_12_renew_limit(self):
  b=self.new_book();r=self.new_reader();l=self.lib.borrow(self.admin,{'book_id':b['id'],'reader_id':r})
  first=l['due_date'];self.lib.renew(self.admin,l['id']);self.lib.renew(self.admin,l['id']);self.fails(lambda:self.lib.renew(self.admin,l['id']))
  self.assertEqual(self.lib.entity('loans',l['id'])['due_date'],(self.lib.today()+timedelta(days=58)).isoformat())
 def test_13_overdue_and_settlement(self):
  b=self.new_book();r=self.new_reader();l=self.lib.borrow(self.admin,{'book_id':b['id'],'reader_id':r})
  with self.lib.db.transaction():self.lib.db.run('UPDATE loans SET due_date=? WHERE id=?',((self.lib.today()-timedelta(days=3)).isoformat(),l['id']))
  self.fails(lambda:self.lib.renew(self.admin,l['id']))
  self.fails(lambda:self.lib.borrow(self.admin,{'book_id':self.new_book()['id'],'reader_id':r}))
  result=self.lib.return_loan(self.admin,l['id'],{'condition':'normal'});self.assertEqual(result['fine_cents'],150)
  self.fails(lambda:self.lib.borrow(self.admin,{'book_id':b['id'],'reader_id':r}))
  f=self.lib.db.one('SELECT * FROM fines WHERE loan_id=?',(l['id'],));self.lib.settle(self.admin,f['id']);self.fails(lambda:self.lib.settle(self.admin,f['id']))
  self.lib.borrow(self.admin,{'book_id':b['id'],'reader_id':r})
 def test_14_lost_damaged_recovery(self):
  for condition,fee in [('lost',5000),('damaged',1000)]:
   b=self.new_book(count=1);r=self.new_reader();l=self.lib.borrow(self.admin,{'book_id':b['id'],'reader_id':r})
   self.assertEqual(self.lib.return_loan(self.admin,l['id'],{'condition':condition})['fine_cents'],fee)
   self.assertEqual(self.lib.book_detail(self.admin,b['id'])['available'],0)
   copy=self.lib.entity('loans',l['id'])['copy_id'];self.lib.recover(self.admin,copy);self.assertEqual(self.lib.book_detail(self.admin,b['id'])['available'],1)
 def test_15_repeated_return(self):
  b=self.new_book();r=self.new_reader();l=self.lib.borrow(self.admin,{'book_id':b['id'],'reader_id':r})
  self.lib.return_loan(self.admin,l['id'],{'condition':'normal'});self.fails(lambda:self.lib.return_loan(self.admin,l['id'],{'condition':'normal'}))
 def test_16_delete_and_stock_guard(self):
  b=self.new_book(count=1);r=self.new_reader();self.lib.borrow(self.admin,{'book_id':b['id'],'reader_id':r})
  self.fails(lambda:self.lib.delete_book(self.admin,b['id']));b.update(total_copies=0);self.fails(lambda:self.lib.save_book(self.admin,b,b['id']))
  self.assertEqual(self.lib.book_detail(self.admin,b['id'])['total_copies'],1)
 def test_17_borrow_failure_rollback(self):
  b=self.new_book(count=1);r=self.new_reader()
  def fail(_):raise RuntimeError('模拟写入失败')
  self.lib.failpoint=fail
  try:
   with self.assertRaises(RuntimeError):self.lib.borrow(self.admin,{'book_id':b['id'],'reader_id':r})
  finally:self.lib.failpoint=None
  self.assertEqual(self.lib.book_detail(self.admin,b['id'])['available'],1)
  self.assertFalse(self.lib.db.rows('SELECT * FROM loans WHERE reader_id=?',(r,)))
 def test_18_return_failure_rollback(self):
  b=self.new_book(count=1);r=self.new_reader();l=self.lib.borrow(self.admin,{'book_id':b['id'],'reader_id':r})
  def fail(_):raise RuntimeError('模拟库存更新失败')
  self.lib.failpoint=fail
  try:
   with self.assertRaises(RuntimeError):self.lib.return_loan(self.admin,l['id'],{'condition':'lost'})
  finally:self.lib.failpoint=None
  self.assertEqual(self.lib.entity('loans',l['id'])['status'],'active');self.assertEqual(self.lib.book_detail(self.admin,b['id'])['on_loan'],1)
  self.assertFalse(self.lib.db.rows('SELECT * FROM fines WHERE loan_id=?',(l['id'],)))
 def test_19_concurrent_last_copy(self):
  b=self.new_book(count=1);readers=[self.new_reader(),self.new_reader()]
  def borrow(r):
   try:self.lib.borrow(self.admin,{'book_id':b['id'],'reader_id':r});return 'ok'
   except Problem:return 'rejected'
  with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(borrow,readers))
  self.assertEqual(results.count('ok'),1);self.assertEqual(self.lib.book_detail(self.admin,b['id'])['available'],0)
 def test_20_foreign_key_and_check(self):
  with self.assertRaises(Exception):
   with self.lib.db.transaction():self.lib.db.run('INSERT INTO copies(id,book_id,barcode,location,status) VALUES(?,?,?,?,?)',(uid(),'missing',uid(),'A','available'))
  with self.assertRaises(Exception):
   with self.lib.db.transaction():self.lib.db.run('UPDATE readers SET borrow_limit=0 WHERE id=?',(self.reader['reader_id'],))
 def test_21_unique_active_copy(self):
  b=self.new_book();r=self.new_reader();l=self.lib.borrow(self.admin,{'book_id':b['id'],'reader_id':r});old=self.lib.entity('loans',l['id'])
  with self.assertRaises(Exception):
   with self.lib.db.transaction():self.lib.db.run('INSERT INTO loans(id,reader_id,book_id,copy_id,borrowed_at,due_date,status,active_pair,active_copy) VALUES(?,?,?,?,?,?,?,?,?)',(uid(),r,b['id'],old['copy_id'],old['borrowed_at'],old['due_date'],'active',uid(),old['copy_id']))
 def test_22_sql_queries_and_stats(self):
  for _,sql in QUERIES.values():self.assertIsInstance(self.lib.db.rows(sql),list)
  self.assertGreater(self.lib.stats(self.admin)['books'],0);self.assertEqual(self.lib.invariants(self.admin),[])
 def test_23_sql_injection_and_unknown_id(self):
  self.assertEqual(self.lib.catalog(self.admin,"' OR 1=1 --"),[]);self.fails(lambda:self.lib.book_detail(self.admin,'missing'),404)
 def test_24_reader_server_admin_routes(self):
  app=Application(self.lib,ENGINE)
  for path in ['/api/sql','/api/system','/api/audit','/api/readers','/api/stats']:
   self.fails(lambda:app.dispatch('GET',path,{},{},self.reader),403)
 def test_25_session_and_disabled_account(self):
  app=Application(self.lib,ENGINE);result,sid=app.login({'username':'reader2','password':'123456'},'test')
  self.assertEqual(app.authenticate('library_session='+sid)[0]['username'],'reader2')
  self.fails(lambda:app.authenticate('library_session=bad'),401)
 def test_26_durable_outbox(self):
  b=self.new_book();job=self.lib.db.one('SELECT * FROM search_outbox WHERE book_id=?',(b['id'],));self.assertEqual(job['revision'],1)
  self.lib.save_book(self.admin,b,b['id']);job=self.lib.db.one('SELECT * FROM search_outbox WHERE book_id=?',(b['id'],));self.assertEqual(job['revision'],2)
 def test_27_reader_update_and_duplicate(self):
  rid=self.new_reader();r=self.lib.entity('readers',rid);r.update(name='更名读者',enabled=1,status='suspended',phone='123')
  self.lib.save_reader(self.admin,r,rid);self.assertEqual(self.lib.entity('readers',rid)['name'],'更名读者')
 def test_28_audit(self):self.assertGreater(self.lib.db.one('SELECT COUNT(*) AS n FROM audit_log')['n'],0)


 def test_29_schema_initialization_is_idempotent(self):
  before=self.lib.db.one('SELECT COUNT(*) AS n FROM books')['n'];self.lib.db.initialize()
  self.assertEqual(self.lib.db.one('SELECT COUNT(*) AS n FROM books')['n'],before)


 def test_30_guest_is_read_only(self):
  guest=self.lib.login('guest','123456');self.assertEqual(guest['role'],'guest')
  self.assertEqual(self.lib.loans(guest),[])
  self.fails(lambda:self.lib.borrow(guest,{}),403)
  self.fails(lambda:self.lib.change_password(guest,{'old_password':'123456','new_password':'aaaaaa'}),403)
  self.fails(lambda:self.lib.borrow(self.admin,{'book_id':self.new_book()['id'],'reader_id':guest['reader_id']}))
  
  with self.lib.db.transaction():self.lib.db.run("UPDATE readers SET status='active' WHERE id=?",(guest['reader_id'],))
  try:self.fails(lambda:self.lib.borrow(self.admin,{'book_id':self.new_book()['id'],'reader_id':guest['reader_id']}))
  finally:
   with self.lib.db.transaction():self.lib.db.run("UPDATE readers SET status='suspended' WHERE id=?",(guest['reader_id'],))
 def test_31_journal_issue_crud(self):
  b=self.new_book();b.update(material_type='journal',publication_year=2026,issue_label='2026年第3期')
  saved=self.lib.save_book(self.admin,b,b['id']);self.assertEqual(saved['material_type'],'journal');self.assertEqual(saved['issue_label'],'2026年第3期')
  b.update(issue_label='');self.fails(lambda:self.lib.save_book(self.admin,b,b['id']),400)
 def test_32_migration_idempotent(self):
  from migrations import upgrade_data,upgrade_schema
  before=self.lib.db.one('SELECT COUNT(*) AS n FROM books')['n'];loans=self.lib.db.one('SELECT COUNT(*) AS n FROM loans')['n']
  upgrade_schema(self.lib.db);upgrade_data(self.lib)
  self.assertEqual(before,self.lib.db.one('SELECT COUNT(*) AS n FROM books')['n']);self.assertEqual(loans,self.lib.db.one('SELECT COUNT(*) AS n FROM loans')['n'])
 def test_33_copy_book_composite_foreign_key(self):
  b=self.new_book();other=self.new_book();r=self.new_reader();copy=self.lib.book_detail(self.admin,b['id'])['copies'][0]
  from service import now
  with self.assertRaises(Exception):
   with self.lib.db.transaction():self.lib.db.run('INSERT INTO loans(id,reader_id,book_id,copy_id,borrowed_at,due_date,status,active_pair,active_copy) VALUES(?,?,?,?,?,?,?,?,?)',(uid(),r,other['id'],copy['id'],now(),self.lib.today().isoformat(),'active',r+':'+other['id'],copy['id']))
 def test_34_catalog_breadth(self):
  rows=[b for b in self.lib.catalog(self.admin) if not b['isbn'].startswith('TEST-')];books=[b for b in rows if b['material_type']=='book'];journals=[b for b in rows if b['material_type']=='journal']
  self.assertEqual(len(books),50);self.assertEqual(len(journals),8)
  self.assertLessEqual(len({b['category_name'] for b in books}),10)
  self.assertTrue(all(len(b['summary'])>=70 for b in books))
  self.assertNotIn('馆员内部工作手册',[b['title'] for b in rows])
 def test_35_author_query_does_not_match_title_substring(self):
  rows=self.lib.catalog(self.admin);intent=interpret('罗');relevance=Relevance('罗',rows,intent)
  sanguo=next(b for b in rows if b['title']=='三国演义');douluo=next(b for b in rows if b['title']=='斗罗大陆')
  self.assertIn(sanguo['id'],relevance.author_ids);self.assertNotIn(douluo['id'],relevance.author_ids)
  self.assertNotIn(douluo['id'],relevance.exact_ids);self.assertIn(douluo['id'],relevance.title_contains_ids)
  self.assertIsNotNone(relevance.evaluate(sanguo,1.1));self.assertIsNotNone(relevance.evaluate(douluo,0.01))
  ranked=sorted(((relevance.evaluate(b,1.0)[0],b['title']) for b in rows if relevance.evaluate(b,1.0)),reverse=True)
  titles=[title for _,title in ranked]
  self.assertEqual(titles[0],'三国演义');self.assertIn('斗罗大陆',titles)
  self.assertLess(titles.index('三国演义'),titles.index('斗罗大陆'))
  self.assertLess(len(ranked),10)
  full=Relevance('罗贯中',rows,interpret('罗贯中'));self.assertEqual(full.author_ids,{sanguo['id']})
  character=dict(sanguo,id='character',title='虚构人物传',authors=['某作家'],topics='主角罗成逆境成长',summary='人物罗成在成长中面对选择。')
  character_relevance=Relevance('罗',rows+[character],interpret('罗'))
  self.assertIn('character',character_relevance.content_contains_ids)
  self.assertIsNotNone(character_relevance.evaluate(character,1.1))
 def test_36_genre_and_topic_constraints(self):
  rows=self.lib.catalog(self.admin)
  intent=interpret('玄幻小说');matches=[b for b in rows if accepts(b,intent)]
  self.assertTrue(matches);self.assertTrue(all('玄幻' in b['topics'] or '玄幻' in b['summary'] for b in matches))
  intent=interpret('中国古典名著');matches=[b for b in rows if accepts(b,intent)]
  self.assertTrue(matches);self.assertTrue(all('名著' in b['topics'] or '四大名著' in b['topics'] for b in matches))
 def test_38_field_aware_theme_ranking(self):
  rows=[b for b in self.lib.catalog(self.admin) if not b['isbn'].startswith('TEST-')]
  query='我想学 SQL 和数据库事务，有什么入门书？'
  relevance=Relevance(query,rows,interpret(query));ranked=[]
  for book in rows:
   result=relevance.evaluate(book,0.9)
   if result:ranked.append((result[0],book))
  ranked.sort(key=lambda item:(-item[0],item[1]['title']))
  titles=[book['title'] for _,book in ranked]
  self.assertIn('数据库系统概论',titles);self.assertIn('数据库系统概念',titles)
  self.assertEqual(titles[0],'数据库系统概论')
  self.assertFalse(any(title in titles[:3] for title in ('人工智能：一种现代的方法','统计学习方法')))
 def test_37_full_sentence_title_is_exact(self):
  rows=self.lib.catalog(self.admin);query='我想找《平凡的世界》'
  relevance=Relevance(query,rows,interpret(query));exact=next(b for b in rows if b['title']=='平凡的世界')
  other=next(b for b in rows if b['title']=='斗破苍穹')
  self.assertEqual(relevance.exact_ids,{exact['id']})
  self.assertIsNotNone(relevance.evaluate(exact,1.2));self.assertIsNone(relevance.evaluate(other,0.01))

class LiveSQLAcceptance(Acceptance):
 def test_live_sql_files_import(self):
  import pylibseekdb,pymysql
  dbname='library_sql_files_'+uid();self.lib.db.run('CREATE DATABASE '+dbname)
  connection=None
  try:
   options=dict(pylibseekdb.connection_options());options.update(database=dbname,autocommit=True,charset='utf8mb4')
   connection=pymysql.connect(**options);cursor=connection.cursor()
   root=Path(__file__).parent
   for sql in (root/'sql/schema.sql').read_text(encoding='utf-8').split(';'):
    if sql.strip():cursor.execute(sql)
   for sql in (root/'sql/seed.sql').read_text(encoding='utf-8').splitlines():
    if sql.strip() and not sql.startswith('--'):cursor.execute(sql)
   cursor.execute('SELECT COUNT(*) FROM books');self.assertEqual(cursor.fetchone()[0],self.lib.db.one("SELECT COUNT(*) AS n FROM books WHERE isbn NOT LIKE 'TEST-%'")['n'])
   cursor.execute('SELECT COUNT(*) FROM copies');self.assertEqual(cursor.fetchone()[0],self.lib.db.one("SELECT COUNT(*) AS n FROM copies c JOIN books b ON b.id=c.book_id WHERE b.isbn NOT LIKE 'TEST-%'")['n'])
   cursor.execute('SELECT COUNT(*) FROM loans');self.assertEqual(cursor.fetchone()[0],2)
   cursor.close()
  finally:
   if connection:connection.close()
   self.lib.db.run('DROP DATABASE '+dbname)

class SemanticAcceptance(Acceptance):
 
 def test_semantic_relevance(self):
  result=ENGINE.search(self.reader,'推荐有关人工智能与未来社会的科幻小说',top_k=5)
  titles=[b['title'] for b in result['items']];self.assertTrue(any(t in titles[:3] for t in ['我，机器人','克拉拉与太阳','仿生人会梦见电子羊吗？']))
 def test_semantic_private(self):
  result=ENGINE.search(self.reader,'馆员内部工作手册',top_k=20)
  self.assertTrue(all(b['is_public']==1 for b in result['items']))
 def test_semantic_live_stock(self):
  book=next(b for b in self.lib.catalog(self.admin) if b['title']=='我，机器人');r=self.new_reader()
  self.lib.borrow(self.admin,{'book_id':book['id'],'reader_id':r})
  result=ENGINE.search(self.admin,'我，机器人',top_k=20);row=next(b for b in result['items'] if b['id']==book['id'])
  self.assertEqual(row['available'],self.lib.book_detail(self.admin,book['id'])['available'])
 def test_semantic_sync_lifecycle(self):
  b=self.new_book(count=1);ENGINE.sync();self.assertEqual(self.lib.entity('books',b['id'])['indexed_revision'],1)
  b.update(title='向量生命周期验收',summary='中文语义检索的新版本。');self.lib.save_book(self.admin,b,b['id'])
  before=ENGINE.search(self.admin,'向量生命周期验收',top_k=20);self.assertNotIn(b['id'],[x['id'] for x in before['items']])
  ENGINE.sync();result=ENGINE.collection.get(ids=[b['id']],include=['documents','metadatas']);self.assertIn('新版本',result['documents'][0])
  b.update(is_public=0);self.lib.save_book(self.admin,b,b['id']);self.assertNotIn(b['id'],[x['id'] for x in ENGINE.search(self.reader,'中文语义检索',top_k=20)['items']])
  ENGINE.sync();self.lib.delete_book(self.admin,b['id']);ENGINE.sync();self.assertEqual(ENGINE.collection.get(ids=[b['id']])['ids'],[])
 def test_semantic_category_filter(self):
  rows=ENGINE.search(self.reader,'人工智能',category='科幻文学',available=True,top_k=10)['items']
  self.assertTrue(rows);self.assertTrue(all(b['category_name']=='科幻文学' and b['available']>0 for b in rows))


 def test_semantic_fantasy_not_scifi_or_sociology(self):
  rows=ENGINE.search(self.reader,'玄幻小说',top_k=20)['items']
  expected={b['id'] for b in self.lib.catalog(self.reader) if '玄幻' in b['topics'].split()}
  self.assertTrue(expected);self.assertEqual({b['id'] for b in rows},expected)
  self.assertTrue(all(b['category_name']=='幻想小说' and '玄幻' in b['topics'] and '科幻' not in b['topics'] for b in rows))
  self.assertNotIn('乡土中国',[b['title'] for b in rows])
 def test_semantic_empty_genre_does_not_fill(self):
  
  self.assertEqual(ENGINE.search(self.reader,'玄幻小说',category='历史社会',top_k=20)['items'],[])
 def test_semantic_journals_and_subject(self):
  rows=ENGINE.search(self.reader,'科普杂志',top_k=20)['items'];self.assertTrue(rows)
  self.assertTrue(all(b['material_type']=='journal' and b['category_name']=='科普期刊' for b in rows))
  rows=ENGINE.search(self.reader,'计算机期刊',top_k=20)['items'];self.assertTrue(rows)
  self.assertTrue(all(b['material_type']=='journal' and b['category_name']=='计算机期刊' for b in rows))
 def test_semantic_classics(self):
  rows=ENGINE.search(self.reader,'推荐中国古典名著',top_k=10)['items'];self.assertTrue(rows)
  self.assertTrue(all(any(t in b['topics'] for t in ('名著','经典')) for b in rows))
 def test_semantic_exact_title_and_author(self):
  rows=ENGINE.search(self.reader,'斗破苍穹',top_k=10)['items'];self.assertEqual(rows[0]['title'],'斗破苍穹')
  rows=ENGINE.search(self.reader,'金庸的武侠小说',top_k=10)['items'];self.assertTrue(rows)
  self.assertTrue(all('金庸' in b['authors'] and b['category_name']=='幻想小说' and '武侠' in b['topics'] for b in rows))
 def test_semantic_unknown_query_empty(self):
  self.assertEqual(ENGINE.search(self.reader,'量子纠缠榴莲种植操作手册',top_k=10)['items'],[])
 def test_semantic_negative_genre(self):
  rows=ENGINE.search(self.reader,'玄幻小说，不要科幻',top_k=10)['items'];self.assertTrue(rows)
  self.assertTrue(all(b['category_name']=='幻想小说' and '玄幻' in b['topics'] and '科幻' not in b['topics'] for b in rows))
 def test_semantic_colloquial_genre(self):
  for query,genre in [('想看点修仙小说','修仙'),('我想看一些玄幻小说','玄幻'),('有玄幻小说吗','玄幻'),('有什么悬疑推理的小说','悬疑')]:
   rows=ENGINE.search(self.reader,query,top_k=10)['items'];self.assertTrue(rows,query)
   self.assertTrue(all(genre in b['topics'] for b in rows),query)
   if genre in ('修仙','玄幻'):self.assertTrue(all(b['category_name']=='幻想小说' for b in rows),query)
 def test_semantic_journal_circulation(self):
  journal=next(b for b in self.lib.catalog(self.admin) if b['material_type']=='journal')
  r=self.new_reader();loan=self.lib.borrow(self.admin,{'book_id':journal['id'],'reader_id':r})
  self.lib.renew(self.admin,loan['id']);self.lib.return_loan(self.admin,loan['id'],{'condition':'normal'})
  self.assertEqual(self.lib.book_detail(self.admin,journal['id'])['available'],journal['available'])
 def test_semantic_specific_subject_not_generic_intro(self):
  rows=ENGINE.search(self.reader,'我想学 SQL 和数据库事务，有什么入门书？',top_k=10)['items'];self.assertTrue(rows)
  self.assertTrue(all(any(t in (b['title']+b['topics']+b['summary']).lower() for t in ('sql','数据库','事务')) for b in rows))
 def test_semantic_single_character_author_title_union(self):
  rows=ENGINE.search(self.reader,'罗',top_k=20)['items'];titles=[b['title'] for b in rows]
  self.assertIn('三国演义',titles);self.assertIn('斗罗大陆',titles)
  self.assertLess(titles.index('三国演义'),titles.index('斗罗大陆'))
  full=ENGINE.search(self.reader,'罗贯中',top_k=5)['items'];self.assertEqual(full[0]['title'],'三国演义')
 def test_semantic_genre_subtype_precision(self):
  rows=ENGINE.search(self.reader,'奇幻小说',top_k=20,material_type='book')['items']
  self.assertEqual({b['title'] for b in rows},{'诡秘之主','哈利·波特与魔法石'})
  novels=ENGINE.search(self.reader,'小说',top_k=20,material_type='book')['items']
  self.assertTrue(novels);self.assertTrue(all(b['material_label']=='小说' for b in novels))
  self.assertNotIn('人工智能：一种现代的方法',[b['title'] for b in novels])
 def test_semantic_author_surname(self):
  rows=ENGINE.search(self.reader,'罗',top_k=10)['items'];titles=[b['title'] for b in rows]
  self.assertIn('三国演义',titles);self.assertIn('斗罗大陆',titles);self.assertLess(titles.index('三国演义'),titles.index('斗罗大陆'))
 def test_semantic_novel_type(self):
  rows=ENGINE.search(self.reader,'小说',top_k=20,material_type='book')['items'];self.assertTrue(rows)
  self.assertTrue(all(b['material_label']=='小说' for b in rows))
  self.assertNotIn('人工智能：一种现代的方法',[b['title'] for b in rows])
 def test_semantic_fantasy_subtype(self):
  rows=ENGINE.search(self.reader,'奇幻小说',top_k=10,material_type='book')['items']
  self.assertEqual({b['title'] for b in rows},{'诡秘之主','哈利·波特与魔法石'})

class JsonResult(unittest.TextTestResult):
 def __init__(self,*a,**kw):super().__init__(*a,**kw);self.records=[]
 def addSuccess(self,test):super().addSuccess(test);self.records.append({'test':test._testMethodName,'status':'passed'})
 def addFailure(self,test,err):super().addFailure(test,err);self.records.append({'test':test._testMethodName,'status':'failed','error':self._exc_info_to_string(err,test)})
 def addError(self,test,err):super().addError(test,err);self.records.append({'test':test._testMethodName,'status':'error','error':self._exc_info_to_string(err,test)})

def main():
 global LIB,ENGINE
 p=argparse.ArgumentParser();p.add_argument('--live',action='store_true');p.add_argument('--output',default='verification-local.json');args=p.parse_args()
 output=Path(args.output);output.parent.mkdir(parents=True,exist_ok=True)
 try:
  directory=tempfile.mkdtemp(prefix='library-acceptance-',dir=str(Path.home()/'seekdb-labs') if args.live else None)
  LIB,ENGINE=create_runtime(directory,'seekdb' if args.live else 'sqlite',args.live)
  suite=unittest.defaultTestLoader.loadTestsFromTestCase(Acceptance)
  if args.live:
   ENGINE.initialize();ENGINE.sync()
   suite.addTest(LiveSQLAcceptance('test_live_sql_files_import'))
   suite.addTests(SemanticAcceptance(name) for name in SemanticAcceptance.__dict__ if name.startswith('test_semantic'))
  result=unittest.TextTestRunner(verbosity=2,resultclass=JsonResult).run(suite)
  if args.live:
   
   queries=['玄幻小说','科普杂志','金庸的武侠小说','罗贯中','罗','小说','废材逆袭成长','量子纠缠榴莲种植操作手册','推荐有关人工智能与未来社会的科幻小说','我想学 SQL 和数据库事务，有什么入门书？','有什么帮助理解人际关系和自我成长的书？']
   searches=[{'query':q,'results':[{'title':b['title'],'distance':b['distance'],'available':b['available']} for b in ENGINE.search(LIB.login('reader','123456'),q,top_k=5)['items']]} for q in queries]
  else:searches=[]
  report={'ok':result.wasSuccessful(),'backend':LIB.db.backend,'tests':result.records,'count':result.testsRun,'semantic_queries':searches,'test_data_dir':directory}
  output.write_text(json.dumps(report,ensure_ascii=False,indent=2,default=float),encoding='utf-8')
  return 0 if result.wasSuccessful() else 1
 except Exception:
  output.write_text(json.dumps({'ok':False,'startup_error':traceback.format_exc()},ensure_ascii=False,indent=2),encoding='utf-8');traceback.print_exc();return 1
if __name__=='__main__':sys.exit(main())

