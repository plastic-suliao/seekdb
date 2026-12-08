import hashlib,hmac,secrets,json,re
from datetime import datetime,date,timedelta,timezone
from retrieval import is_fiction

TZ=timezone(timedelta(hours=8))
def now():return datetime.now(TZ).isoformat(timespec='seconds')
def uid():return secrets.token_hex(12)
def password_hash(password):
 salt=secrets.token_hex(16);return salt+':'+hashlib.pbkdf2_hmac('sha256',password.encode(),salt.encode(),200000).hex()
def verify_password(password,stored):
 salt,hashed=stored.split(':');return hmac.compare_digest(hashed,hashlib.pbkdf2_hmac('sha256',password.encode(),salt.encode(),200000).hex())
class Problem(Exception):
 def __init__(self,message,status=400):super().__init__(message);self.status=status

def text(data,key,limit=200,required=True):
 value=data.get(key,'')
 if not isinstance(value,str):raise Problem(key+' 必须是文本')
 value=value.strip()
 if len(value)>limit or (required and not value):raise Problem(key+' 不能为空且长度不能超过 '+str(limit))
 return value

def integer(data,key,low,high,default=None):
 value=data.get(key,default)
 if isinstance(value,bool) or not isinstance(value,int) or not low<=value<=high:raise Problem(key+' 必须是 '+str(low)+' 至 '+str(high)+' 的整数')
 return value

def valid_date(value):
 try:
  if not isinstance(value,str) or date.fromisoformat(value).isoformat()!=value:raise ValueError()
  return value
 except (ValueError,TypeError):raise Problem('日期格式应为 YYYY-MM-DD')

CATALOG_SQL='''SELECT b.*,c.name AS category_name,COALESCE(s.total_copies,0) AS total_copies,
 COALESCE(s.available,0) AS available,COALESCE(s.on_loan,0) AS on_loan,
 COALESCE(s.damaged,0) AS damaged,COALESCE(s.lost,0) AS lost
 FROM books b JOIN categories c ON b.category_id=c.id LEFT JOIN
 (SELECT book_id,COUNT(*) AS total_copies,SUM(CASE WHEN status='available' THEN 1 ELSE 0 END) AS available,
 SUM(CASE WHEN status='on_loan' THEN 1 ELSE 0 END) AS on_loan,
 SUM(CASE WHEN status='damaged' THEN 1 ELSE 0 END) AS damaged,SUM(CASE WHEN status='lost' THEN 1 ELSE 0 END) AS lost
 FROM copies WHERE status<>'retired' GROUP BY book_id) s ON s.book_id=b.id'''
LOAN_SQL='''SELECT l.*,b.title,b.isbn,r.name AS reader_name,r.reader_no,c.barcode,c.location,
 COALESCE(f.amount_cents,0) AS fine_cents,COALESCE(f.paid,0) AS fine_paid,f.reason AS fine_reason,f.id AS fine_id
 FROM loans l JOIN books b ON b.id=l.book_id JOIN readers r ON r.id=l.reader_id
 JOIN copies c ON c.id=l.copy_id LEFT JOIN fines f ON f.loan_id=l.id'''

class Library:
 def __init__(self,db):self.db=db;self.today=lambda:datetime.now(TZ).date();self.failpoint=None
 def require_admin(self,actor):
  if not actor or actor['role']!='admin':raise Problem('该操作需要管理员权限',403)
 def user(self,user_id):
  return self.db.one("SELECT u.id,u.username,CASE WHEN u.username='guest' THEN 'guest' ELSE u.role END AS role,u.enabled,r.id AS reader_id,r.name FROM users u LEFT JOIN readers r ON r.user_id=u.id WHERE u.id=?",(user_id,))
 def login(self,username,password):
  u=self.db.one('SELECT * FROM users WHERE username=?',(username,))
  if not u or not u['enabled'] or not verify_password(password,u['password_hash']):raise Problem('用户名或密码错误，或账户已停用',401)
  return self.user(u['id'])
 def audit(self,actor,action,object_id,detail):
  self.db.run('INSERT INTO audit_log(id,actor_id,action,object_id,detail,created_at) VALUES(?,?,?,?,?,?)',(uid(),actor['id'],action,object_id,json.dumps(detail,ensure_ascii=False),now()))
 def entity(self,table,item_id):
  if table not in ('books','readers','loans','copies','fines'):raise ValueError(table)
  row=self.db.one('SELECT * FROM '+table+' WHERE id=?',(item_id,))
  if not row:raise Problem('记录不存在',404)
  return row
 def catalog(self,actor,keyword='',category='',available=False,material_type=''):
  sql=CATALOG_SQL+' WHERE b.deleted=0';params=[]
  if actor['role']!='admin':sql+=' AND b.is_public=1'
  if keyword:
   sql+=' AND (b.title LIKE ? OR b.isbn LIKE ? OR b.summary LIKE ? OR b.topics LIKE ? OR EXISTS (SELECT 1 FROM book_authors ba JOIN authors a ON a.id=ba.author_id WHERE ba.book_id=b.id AND a.name LIKE ?))';params+=['%'+keyword+'%']*5
  if category:sql+=' AND c.name=?';params.append(category)
  if available:sql+=' AND COALESCE(s.available,0)>0'
  if material_type:
   if material_type not in ('book','journal'):raise Problem('文献类型不合法')
   sql+=' AND b.material_type=?';params.append(material_type)
  rows=self.db.rows(sql+' ORDER BY b.title,b.issue_label,b.id',params)
  authors=self.db.rows('SELECT ba.book_id,a.name FROM book_authors ba JOIN authors a ON a.id=ba.author_id ORDER BY a.name')
  amap={}
  for a in authors:amap.setdefault(a['book_id'],[]).append(a['name'])
  for b in rows:
   b['authors']=amap.get(b['id'],[])
   b['material_label']=('期刊杂志' if b.get('material_type')=='journal' else '小说' if is_fiction(b) else '图书')
   b['search_text']=self.document(b)
  return rows
 def document(self,b):return '书名：'+b['title']+'。作者：'+'、'.join(b['authors'])+'。分类：'+b['category_name']+'。类型：'+('期刊杂志' if b.get('material_type')=='journal' else b.get('material_label','图书'))+'。主题：'+b['topics']+'。简介：'+b['summary']
 def book_detail(self,actor,book_id):
  b=next((b for b in self.catalog(actor) if b['id']==book_id),None)
  if b is None:raise Problem('图书不存在或不允许访问',404)
  if actor['role']=='admin':b['copies']=self.db.rows('SELECT * FROM copies WHERE book_id=? ORDER BY barcode',(book_id,))
  return b
 def queue(self,book_id):
  b=self.entity('books',book_id)
  self.db.run('DELETE FROM search_outbox WHERE book_id=?',(book_id,))
  self.db.run('INSERT INTO search_outbox(book_id,revision) VALUES(?,?)',(book_id,b['revision']))
 def named(self,table,name):
  if table not in ('authors','categories'):raise ValueError(table)
  row=self.db.one('SELECT id FROM '+table+' WHERE name=?',(name,))
  if row:return row['id']
  item_id=uid();self.db.run('INSERT INTO '+table+'(id,name) VALUES(?,?)',(item_id,name));return item_id
 def save_book(self,actor,data,book_id=None):
  self.require_admin(actor)
  title_=text(data,'title',200);isbn=text(data,'isbn',64);summary=text(data,'summary',5000);category=text(data,'category_name',80)
  topics=text(data,'topics',500,False);price=integer(data,'price_cents',0,10000000);public=integer(data,'is_public',0,1,1)
  count=integer(data,'total_copies',0,100,1);location=text(data,'location',80,False) or 'A区-01架'
  kind=data.get('material_type','book');year=integer(data,'publication_year',0,2100,0);issue=text(data,'issue_label',80,False)
  if kind not in ('book','journal'):raise Problem('文献类型只能为图书或期刊')
  if kind=='journal' and (not issue or not year):raise Problem('期刊必须登记年份与期次')
  authors=data.get('authors')
  if not isinstance(authors,list) or not 1<=len(authors)<=10 or any(not isinstance(a,str) or not a.strip() or len(a)>80 for a in authors):raise Problem('作者应为 1 至 10 个姓名组成的列表')
  with self.db.transaction():
   old=self.entity('books',book_id) if book_id else None
   if old and old['deleted']:raise Problem('图书已删除',404)
   if self.db.one('SELECT id FROM books WHERE isbn=? AND id<>?',(isbn,book_id or '')):raise Problem('图书编号/ISBN 已存在',409)
   cat=self.named('categories',category)
   if old:
    self.db.run('UPDATE books SET title=?,isbn=?,category_id=?,summary=?,topics=?,price_cents=?,is_public=?,revision=revision+1 WHERE id=?',(title_,isbn,cat,summary,topics,price,public,book_id))
    self.db.run('DELETE FROM book_authors WHERE book_id=?',(book_id,))
   else:
    book_id=uid();self.db.run('INSERT INTO books(id,isbn,title,category_id,summary,topics,price_cents,is_public,created_at) VALUES(?,?,?,?,?,?,?,?,?)',(book_id,isbn,title_,cat,summary,topics,price,public,now()))
   self.db.run('UPDATE books SET material_type=?,publication_year=?,issue_label=? WHERE id=?',(kind,year,issue,book_id))
   for name in dict.fromkeys(a.strip() for a in authors):self.db.run('INSERT INTO book_authors(book_id,author_id) VALUES(?,?)',(book_id,self.named('authors',name)))
   copies=self.db.rows("SELECT * FROM copies WHERE book_id=? AND status<>'retired' ORDER BY barcode",(book_id,));delta=count-len(copies)
   if delta<0:
    removable=[c for c in copies if c['status']=='available']
    if len(removable)<-delta:raise Problem('只能减少在馆可借副本；借出、遗失或破损的副本不能直接删除',409)
    for c in removable[:-delta]:self.db.run("UPDATE copies SET status='retired' WHERE id=?",(c['id'],))
   for _ in range(max(0,delta)):
    copy_id=uid();self.db.run('INSERT INTO copies(id,book_id,barcode,location,status) VALUES(?,?,?,?,?)',(copy_id,book_id,'CP-'+copy_id[:12].upper(),location,'available'))
   self.queue(book_id);self.audit(actor,'编辑图书' if old else '新增图书',book_id,{'title':title_,'copies':count})
  return self.book_detail(actor,book_id)
 def delete_book(self,actor,book_id):
  self.require_admin(actor)
  with self.db.transaction():
   b=self.entity('books',book_id)
   if b['deleted']:raise Problem('图书已删除',409)
   if self.db.one("SELECT id FROM loans WHERE book_id=? AND status='active'",(book_id,)):raise Problem('该图书仍有未结束借阅，不能删除',409)
   self.db.run('UPDATE books SET deleted=1,revision=revision+1 WHERE id=?',(book_id,));self.db.run("UPDATE copies SET status='retired' WHERE book_id=?",(book_id,))
   self.queue(book_id);self.audit(actor,'删除图书',book_id,{'title':b['title']})
  return {'message':'图书已删除；历史借阅保留，检索将同步移除'}
 def readers(self,actor):
  self.require_admin(actor)
  return self.db.rows('''SELECT r.*,u.username,u.enabled,COALESCE(s.active_count,0) AS active_count,COALESCE(f.unpaid_cents,0) AS unpaid_cents FROM readers r JOIN users u ON u.id=r.user_id
  LEFT JOIN (SELECT reader_id,COUNT(*) AS active_count FROM loans WHERE status='active' GROUP BY reader_id) s ON s.reader_id=r.id
  LEFT JOIN (SELECT reader_id,SUM(amount_cents) AS unpaid_cents FROM fines WHERE paid=0 GROUP BY reader_id) f ON f.reader_id=r.id ORDER BY r.reader_no''')
 def save_reader(self,actor,data,reader_id=None):
  self.require_admin(actor)
  name=text(data,'name',80);number=text(data,'reader_no',64);phone=text(data,'phone',32,False);limit=integer(data,'borrow_limit',1,20,5)
  expiry=valid_date(text(data,'valid_until',10));status=text(data,'status',16)
  if status not in ('active','suspended'):raise Problem('读者状态不合法')
  enabled=integer(data,'enabled',0,1,1)
  with self.db.transaction():
   if self.db.one('SELECT id FROM readers WHERE reader_no=? AND id<>?',(number,reader_id or '')):raise Problem('读者证号已存在',409)
   if reader_id:
    r=self.entity('readers',reader_id)
    self.db.run('UPDATE readers SET name=?,reader_no=?,phone=?,borrow_limit=?,valid_until=?,status=? WHERE id=?',(name,number,phone,limit,expiry,status,reader_id))
    self.db.run('UPDATE users SET enabled=? WHERE id=?',(enabled,r['user_id']))
   else:
    username=text(data,'username',80);password=text(data,'password',128)
    if not re.fullmatch(r'[A-Za-z0-9_]{3,40}',username):raise Problem('用户名应为 3 至 40 位字母、数字或下划线')
    if len(password)<6:raise Problem('密码至少 6 位')
    if self.db.one('SELECT id FROM users WHERE username=?',(username,)):raise Problem('用户名已存在',409)
    user_id=uid();reader_id=uid()
    self.db.run('INSERT INTO users(id,username,password_hash,role,enabled,created_at) VALUES(?,?,?,?,?,?)',(user_id,username,password_hash(password),'reader',enabled,now()))
    self.db.run('INSERT INTO readers(id,user_id,reader_no,name,phone,status,borrow_limit,valid_until) VALUES(?,?,?,?,?,?,?,?)',(reader_id,user_id,number,name,phone,status,limit,expiry))
   self.audit(actor,'维护读者',reader_id,{'name':name,'status':status,'enabled':enabled})
  return {'id':reader_id,'message':'读者信息已保存'}
 def eligibility(self,reader_id):
  r=self.entity('readers',reader_id);u=self.db.one('SELECT username,enabled FROM users WHERE id=?',(r['user_id'],))
  if u['username']=='guest':raise Problem('游客账号仅供查询，不能办理借阅',409)
  if not u['enabled'] or r['status']!='active' or r['valid_until']<self.today().isoformat():raise Problem('读者借阅资格已暂停、过期或账户已停用',409)
  if self.db.one('SELECT id FROM fines WHERE reader_id=? AND paid=0',(reader_id,)):raise Problem('读者有未结清费用，请先处理',409)
  if self.db.one("SELECT id FROM loans WHERE reader_id=? AND status='active' AND due_date<?",(reader_id,self.today().isoformat())):raise Problem('读者有逾期未还图书，请先归还',409)
  return r
 def borrow(self,actor,data):
  self.require_admin(actor);reader_id=text(data,'reader_id',64);book_id=text(data,'book_id',64)
  with self.db.transaction():
   r=self.eligibility(reader_id);b=self.entity('books',book_id)
   if b['deleted']:raise Problem('图书已删除',404)
   if self.db.one("SELECT id FROM loans WHERE reader_id=? AND book_id=? AND status='active'",(reader_id,book_id)):raise Problem('该读者已借阅此书，不能重复借阅',409)
   active=self.db.one("SELECT COUNT(*) AS n FROM loans WHERE reader_id=? AND status='active'",(reader_id,))['n']
   if active>=r['borrow_limit']:raise Problem('已达到该读者的借阅数量上限',409)
   c=self.db.one("SELECT * FROM copies WHERE book_id=? AND status='available' ORDER BY barcode LIMIT 1",(book_id,))
   if not c:raise Problem('库存不足，暂无可借副本',409)
   loan_id=uid();due=(self.today()+timedelta(days=30)).isoformat()
   if self.db.run("UPDATE copies SET status='on_loan' WHERE id=? AND status='available'",(c['id'],))!=1:raise Problem('该副本刚被借走，请重试',409)
   if self.failpoint:self.failpoint('after_stock')
   self.db.run('INSERT INTO loans(id,reader_id,book_id,copy_id,borrowed_at,due_date,status,active_pair,active_copy) VALUES(?,?,?,?,?,?,?,?,?)',(loan_id,reader_id,book_id,c['id'],now(),due,'active',reader_id+':'+book_id,c['id']))
   self.audit(actor,'借书',loan_id,{'title':b['title'],'reader':r['name'],'barcode':c['barcode'],'due':due})
  return {'id':loan_id,'due_date':due,'message':'借阅成功，应还日期 '+due}
 def loans(self,actor):
  sql=LOAN_SQL;params=[]
  if actor['role']!='admin':sql+=' WHERE l.reader_id=?';params=[actor['reader_id']]
  rows=self.db.rows(sql+' ORDER BY l.borrowed_at DESC,l.id',params)
  for row in rows:row['overdue_days']=max(0,(self.today()-date.fromisoformat(row['due_date'])).days) if row['status']=='active' else 0
  return rows
 def return_loan(self,actor,loan_id,data):
  self.require_admin(actor);condition=text(data,'condition',16)
  if condition not in ('normal','lost','damaged'):raise Problem('归还状态不合法')
  with self.db.transaction():
   l=self.entity('loans',loan_id)
   if l['status']!='active':raise Problem('该借阅已结束，请勿重复归还',409)
   b=self.entity('books',l['book_id']);overdue=max(0,(self.today()-date.fromisoformat(l['due_date'])).days)
   fee=overdue*50;reasons=[]
   if overdue:reasons.append('逾期 '+str(overdue)+' 天 × 0.50 元')
   if condition=='lost':fee+=b['price_cents'];reasons.append('遗失按图书演示定价赔偿')
   if condition=='damaged':fee+=max(100,b['price_cents']//5);reasons.append('破损按演示定价 20%（最低 1 元）赔偿')
   status='returned' if condition=='normal' else condition
   self.db.run('UPDATE loans SET status=?,returned_at=?,active_pair=NULL,active_copy=NULL WHERE id=?',(status,now(),loan_id))
   if self.failpoint:self.failpoint('after_loan_close')
   self.db.run('UPDATE copies SET status=? WHERE id=?',('available' if condition=='normal' else condition,l['copy_id']))
   if fee:self.db.run('INSERT INTO fines(id,loan_id,reader_id,amount_cents,reason) VALUES(?,?,?,?,?)',(uid(),loan_id,l['reader_id'],fee,'；'.join(reasons)))
   self.audit(actor,'归还/异常结案',loan_id,{'condition':condition,'fee_cents':fee})
  return {'message':'借阅已结束'+('，待结清费用 '+format(fee/100,'.2f')+' 元' if fee else ''),'fine_cents':fee}
 def renew(self,actor,loan_id):
  self.require_admin(actor)
  with self.db.transaction():
   l=self.entity('loans',loan_id)
   if l['status']!='active':raise Problem('已结束的借阅不能续借',409)
   self.eligibility(l['reader_id'])
   if l['renew_count']>=2:raise Problem('已达到最多 2 次续借上限',409)
   due=(date.fromisoformat(l['due_date'])+timedelta(days=14)).isoformat()
   self.db.run('UPDATE loans SET due_date=?,renew_count=renew_count+1 WHERE id=?',(due,loan_id));self.audit(actor,'续借',loan_id,{'due_date':due})
  return {'message':'续借成功，应还日期 '+due,'due_date':due}
 def settle(self,actor,fine_id):
  self.require_admin(actor)
  with self.db.transaction():
   f=self.entity('fines',fine_id)
   if f['paid']:raise Problem('费用已结清，请勿重复操作',409)
   self.db.run('UPDATE fines SET paid=1,paid_at=? WHERE id=?',(now(),fine_id));self.audit(actor,'费用结清',fine_id,{'cents':f['amount_cents']})
  return {'message':'已登记费用结清（课程系统不连接实际支付）'}
 def recover(self,actor,copy_id):
  self.require_admin(actor)
  with self.db.transaction():
   c=self.entity('copies',copy_id);b=self.entity('books',c['book_id'])
   if b['deleted'] or c['status'] not in ('lost','damaged'):raise Problem('仅可将未删除图书的遗失找回或破损修复副本恢复入馆',409)
   self.db.run("UPDATE copies SET status='available' WHERE id=?",(copy_id,));self.audit(actor,'找回/修复副本',copy_id,{'before':c['status']})
  return {'message':'副本已恢复可借；赔偿结算记录保留'}
 def change_password(self,actor,data):
  if actor['username']=='guest':raise Problem('公共游客账号不能修改密码',403)
  old=text(data,'old_password',128);new=text(data,'new_password',128)
  if len(new)<6:raise Problem('新密码至少 6 位')
  with self.db.transaction():
   u=self.db.one('SELECT password_hash FROM users WHERE id=?',(actor['id'],))
   if not verify_password(old,u['password_hash']):raise Problem('原密码不正确',403)
   self.db.run('UPDATE users SET password_hash=? WHERE id=?',(password_hash(new),actor['id']));self.audit(actor,'修改密码',actor['id'],{})
  return {'message':'密码已更新，请重新登录'}
 def stats(self,actor):
  self.require_admin(actor);today=self.today().isoformat()
  return {'books':self.db.one('SELECT COUNT(*) AS n FROM books WHERE deleted=0')['n'],
   'readers':self.db.one('SELECT COUNT(*) AS n FROM readers')['n'],
   'copies':self.db.one("SELECT COUNT(*) AS n FROM copies WHERE status<>'retired'")['n'],
   'available':self.db.one("SELECT COUNT(*) AS n FROM copies WHERE status='available'")['n'],
   'active':self.db.one("SELECT COUNT(*) AS n FROM loans WHERE status='active'")['n'],
   'overdue':self.db.one("SELECT COUNT(*) AS n FROM loans WHERE status='active' AND due_date<?",(today,))['n'],
   'popular':self.db.rows('''SELECT b.title,COUNT(l.id) AS borrow_count FROM books b LEFT JOIN loans l ON l.book_id=b.id WHERE b.deleted=0 GROUP BY b.id,b.title ORDER BY borrow_count DESC,b.title LIMIT 10'''),
   'categories':self.db.rows('''SELECT c.name,COUNT(b.id) AS book_count FROM categories c JOIN books b ON b.category_id=c.id WHERE b.deleted=0 GROUP BY c.id,c.name ORDER BY book_count DESC'''),
   'overdue_loans':[x for x in self.loans(actor) if x['overdue_days']>0],
   'fees':self.db.one('SELECT COALESCE(SUM(amount_cents),0) AS total,COALESCE(SUM(CASE WHEN paid=0 THEN amount_cents ELSE 0 END),0) AS unpaid FROM fines')}
 def invariants(self,actor):
  self.require_admin(actor)
  return self.db.rows('''SELECT c.id,c.status,COUNT(l.id) AS active_loans FROM copies c LEFT JOIN loans l ON l.copy_id=c.id AND l.status='active' GROUP BY c.id,c.status HAVING (c.status='on_loan' AND COUNT(l.id)<>1) OR (c.status<>'on_loan' AND COUNT(l.id)<>0)''')
