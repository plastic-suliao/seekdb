import argparse,json,secrets,threading,time,traceback,re,decimal
from pathlib import Path
from urllib.parse import urlsplit,parse_qs
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from http.cookies import SimpleCookie
from service import Problem,text,integer
from runtime import create_runtime

QUERIES={
 'catalog':('馆藏关联查询',"SELECT b.isbn,b.title,c.name AS category,a.name AS author FROM books b JOIN categories c ON c.id=b.category_id JOIN book_authors ba ON ba.book_id=b.id JOIN authors a ON a.id=ba.author_id WHERE b.deleted=0 ORDER BY b.title,a.name"),
 'loans':('借阅多表 JOIN',"SELECT r.reader_no,r.name,b.title,c.barcode,l.status,l.due_date FROM loans l JOIN readers r ON r.id=l.reader_id JOIN books b ON b.id=l.book_id JOIN copies c ON c.id=l.copy_id ORDER BY l.due_date"),
 'popular':('热门图书聚合统计',"SELECT b.title,COUNT(l.id) AS borrow_count FROM books b LEFT JOIN loans l ON l.book_id=b.id WHERE b.deleted=0 GROUP BY b.id,b.title ORDER BY borrow_count DESC,b.title"),
 'stock':('馆藏状态聚合统计',"SELECT b.title,c.status,COUNT(c.id) AS quantity FROM books b JOIN copies c ON c.book_id=b.id WHERE b.deleted=0 AND c.status<>'retired' GROUP BY b.id,b.title,c.status ORDER BY b.title,c.status"),
 'constraints':('库存与借阅一致性检查',"SELECT c.id,c.status,COUNT(l.id) AS active_loans FROM copies c LEFT JOIN loans l ON l.copy_id=c.id AND l.status='active' GROUP BY c.id,c.status HAVING (c.status='on_loan' AND COUNT(l.id)<>1) OR (c.status<>'on_loan' AND COUNT(l.id)<>0)")
}

class Application:
 def __init__(self,lib,semantic):self.lib=lib;self.semantic=semantic;self.sessions={};self.failures={};self.lock=threading.RLock()
 def authenticate(self,cookie):
  try:
   jar=SimpleCookie();jar.load(cookie or '');sid=jar['library_session'].value
  except (KeyError,ValueError):raise Problem('请先登录',401)
  with self.lock:
   session=self.sessions.get(sid)
   if not session or session['expires']<time.time():self.sessions.pop(sid,None);raise Problem('登录已过期，请重新登录',401)
   actor=self.lib.user(session['user_id'])
   if not actor or not actor['enabled']:self.sessions.pop(sid,None);raise Problem('账户已停用',401)
   return actor,session,sid
 def login(self,data,ip):
  username=text(data,'username',80);password=text(data,'password',128);key=(ip,username)
  with self.lock:
   count,until=self.failures.get(key,(0,0))
   if count>=5 and until>time.time():raise Problem('登录失败次数过多，请 60 秒后重试',429)
   try:actor=self.lib.login(username,password)
   except Problem:
    self.failures[key]=((count+1) if until>time.time() else 1,time.time()+60)
    if len(self.failures)>500:self.failures={k:v for k,v in self.failures.items() if v[1]>time.time()}
    raise
   self.failures.pop(key,None)
   self.sessions={k:v for k,v in self.sessions.items() if v['expires']>time.time()}
   sid=secrets.token_urlsafe(32);session={'user_id':actor['id'],'csrf':secrets.token_urlsafe(24),'expires':time.time()+8*3600};self.sessions[sid]=session
   return {'user':actor,'csrf':session['csrf']},sid
 def dispatch(self,method,path,params,data,actor):
  lib=self.lib
  if method=='GET':
   if path=='/api/books':return {'items':lib.catalog(actor,params.get('keyword',''),params.get('category',''),params.get('available')=='1',params.get('material_type',''))}
   if path=='/api/readers':return {'items':lib.readers(actor)}
   if path=='/api/loans':return {'items':lib.loans(actor)}
   if path=='/api/stats':return lib.stats(actor)
   if path=='/api/search':
    query=params.get('q','').strip()
    if not query or len(query)>500:raise Problem('请输入 1 至 500 字的找书需求')
    try:k=int(params.get('k','20'))
    except ValueError:raise Problem('Top-K 必须为整数')
    if not 1<=k<=20:raise Problem('Top-K 应在 1 至 20 之间')
    if not self.semantic:raise Problem('当前为纯 SQL 测试模式，未启用 SeekDB 检索',503)
    return self.semantic.search(actor,query,params.get('category',''),params.get('available')=='1',k,material_type=params.get('material_type',''))
   if path=='/api/system':
    lib.require_admin(actor)
    return {'business_db':lib.db.backend,'semantic':self.semantic.status() if self.semantic else {'ready':False,'error':'仅SQL测试模式','pending':0},'schema':(Path(__file__).parent/'sql/schema.sql').read_text(encoding='utf-8'),'sql_queries':{k:v[0] for k,v in QUERIES.items()},'outbox':lib.db.rows('SELECT * FROM search_outbox'),'inconsistencies':lib.invariants(actor)}
   if path=='/api/audit':
    lib.require_admin(actor);return {'items':lib.db.rows('SELECT a.*,u.username FROM audit_log a JOIN users u ON u.id=a.actor_id ORDER BY a.created_at DESC,a.id LIMIT 100')}
   if path=='/api/sql':
    lib.require_admin(actor);name=params.get('name','catalog')
    if name not in QUERIES:raise Problem('未定义的 SQL 查询')
    title_,sql=QUERIES[name];return {'title':title_,'sql':sql,'rows':lib.db.rows(sql)}
   m=re.fullmatch(r'/api/books/([a-f0-9]+)',path)
   if m:return lib.book_detail(actor,m[1])
   m=re.fullmatch(r'/api/similar/([a-f0-9]+)',path)
   if m:
    if not self.semantic:raise Problem('未启用 SeekDB',503)
    return self.semantic.search(actor,'相似图书',top_k=5,similar_id=m[1])
  if method=='POST':
   if path=='/api/books':return lib.save_book(actor,data)
   if path=='/api/readers':return lib.save_reader(actor,data)
   if path=='/api/loans':return lib.borrow(actor,data)
   if path=='/api/password':return lib.change_password(actor,data)
   if path=='/api/sync':
    lib.require_admin(actor)
    if not self.semantic:raise Problem('未启用 SeekDB',503)
    if not self.semantic.ready:raise Problem('索引正在初始化，请稍后重试',503)
    return self.semantic.sync()
   m=re.fullmatch(r'/api/loans/([a-f0-9]+)/(return|renew)',path)
   if m:return lib.return_loan(actor,m[1],data) if m[2]=='return' else lib.renew(actor,m[1])
   m=re.fullmatch(r'/api/fines/([a-f0-9]+)/settle',path)
   if m:return lib.settle(actor,m[1])
   m=re.fullmatch(r'/api/copies/([a-f0-9]+)/recover',path)
   if m:return lib.recover(actor,m[1])
  if method=='PUT':
   m=re.fullmatch(r'/api/books/([a-f0-9]+)',path)
   if m:return lib.save_book(actor,data,m[1])
   m=re.fullmatch(r'/api/readers/([a-f0-9]+)',path)
   if m:return lib.save_reader(actor,data,m[1])
  if method=='DELETE':
   m=re.fullmatch(r'/api/books/([a-f0-9]+)',path)
   if m:return lib.delete_book(actor,m[1])
  raise Problem('接口不存在',404)

class Handler(BaseHTTPRequestHandler):
 server_version='Library/1.0'
 def log_message(self,fmt,*args):print(self.log_date_time_string(),fmt%args,flush=True)
 def send(self,status,payload,headers=None):
  raw=json.dumps(payload,ensure_ascii=False,default=lambda x:float(x) if isinstance(x,decimal.Decimal) else str(x)).encode('utf-8')
  self.send_response(status);self.send_header('Content-Type','application/json; charset=utf-8');self.send_header('Content-Length',str(len(raw)));self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff')
  for k,v in (headers or {}).items():self.send_header(k,v)
  self.end_headers();self.wfile.write(raw)
 def handle_request(self):
  app=self.server.app
  try:
   host=self.headers.get('Host','')
   if not re.fullmatch(r'(localhost|127\.0\.0\.1)(:\d+)?',host):raise Problem('仅允许本机访问',403)
   url=urlsplit(self.path);path=url.path;params={k:v[-1] for k,v in parse_qs(url.query).items()}
   if self.command=='GET' and path in ('/','/style.css','/app.js','/er.svg'):
    file={'/':'index.html','/style.css':'style.css','/app.js':'app.js','/er.svg':'er.svg'}[path];raw=(Path(__file__).parent/'web'/file).read_bytes()
    self.send_response(200);self.send_header('Content-Type',{'/':'text/html; charset=utf-8','/style.css':'text/css; charset=utf-8','/app.js':'application/javascript; charset=utf-8','/er.svg':'image/svg+xml'}[path]);self.send_header('Content-Length',str(len(raw)));self.send_header('Cache-Control','no-cache');self.send_header('X-Content-Type-Options','nosniff');self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'");self.end_headers();self.wfile.write(raw);return
   if self.command=='GET' and path=='/api/health':self.send(200,{'ok':True});return
   data={}
   if self.command in ('POST','PUT','DELETE'):
    origin=self.headers.get('Origin')
    if origin and origin!='http://'+host:raise Problem('请求来源不允许',403)
    try:length=int(self.headers.get('Content-Length','0'))
    except ValueError:raise Problem('无效的请求长度')
    if length<0 or length>65536:raise Problem('请求内容过大',413)
    if length:
     if not self.headers.get('Content-Type','').startswith('application/json'):raise Problem('请使用 JSON 请求',415)
     try:data=json.loads(self.rfile.read(length))
     except (ValueError,UnicodeError):raise Problem('JSON 格式不正确')
     if not isinstance(data,dict):raise Problem('请求内容必须为 JSON 对象')
   if self.command=='POST' and path=='/api/login':
    result,sid=app.login(data,self.client_address[0]);self.send(200,result,{'Set-Cookie':'library_session='+sid+'; HttpOnly; SameSite=Strict; Path=/; Max-Age=28800'});return
   actor,session,sid=app.authenticate(self.headers.get('Cookie'))
   if self.command=='GET' and path=='/api/me':self.send(200,{'user':actor,'csrf':session['csrf']});return
   if self.command!='GET' and not secrets.compare_digest(self.headers.get('X-CSRF-Token',''),session['csrf']):raise Problem('操作验证已失效，请刷新页面',403)
   if self.command=='POST' and path=='/api/logout':
    app.sessions.pop(sid,None);self.send(200,{'message':'已退出'},{'Set-Cookie':'library_session=; HttpOnly; SameSite=Strict; Path=/; Max-Age=0'});return
   result=app.dispatch(self.command,path,params,data,actor)
   if self.command!='GET' and app.semantic:app.semantic.event.set()
   if path=='/api/password':
    with app.lock:app.sessions={k:v for k,v in app.sessions.items() if v['user_id']!=actor['id']}
   self.send(200,result)
  except Problem as e:self.send(e.status,{'error':str(e)})
  except Exception as e:
   traceback.print_exc()
   
   code=409 if any(x in str(e).lower() for x in ('unique','duplicate','constraint','foreign key')) else 500
   self.send(code,{'error':'数据约束冲突，操作已回滚' if code==409 else '操作未完成，数据库事务已回滚。请查看终端日志。'})
 def do_GET(self):self.handle_request()
 def do_POST(self):self.handle_request()
 def do_PUT(self):self.handle_request()
 def do_DELETE(self):self.handle_request()

def main():
 p=argparse.ArgumentParser();p.add_argument('--port',type=int,default=8765);p.add_argument('--data-dir');p.add_argument('--sql-test',action='store_true');args=p.parse_args()
 lib,semantic=create_runtime(args.data_dir,'sqlite' if args.sql_test else 'seekdb',not args.sql_test)
 if semantic:semantic.start()
 httpd=ThreadingHTTPServer(('127.0.0.1',args.port),Handler);httpd.daemon_threads=True;httpd.app=Application(lib,semantic)
 print('智能图书馆系统 http://localhost:'+str(args.port),flush=True);print('业务数据库：SeekDB Embedded / smart_library',flush=True);print('管理员 admin / 123456；游客 guest / 123456；读者 reader / 123456',flush=True)
 try:httpd.serve_forever()
 except KeyboardInterrupt:pass
 finally:
  if semantic:semantic.stop()
  httpd.server_close()
if __name__=='__main__':main()

