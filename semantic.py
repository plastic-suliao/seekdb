import os,threading,time,traceback
from pathlib import Path
from service import Problem
from retrieval import interpret,accepts,Relevance,select,selection_mode

class Semantic:
 def __init__(self,lib,client):
  self.lib=lib;self.client=client;self.lock=threading.RLock();self.event=threading.Event();self.stopping=False
  self.ready=False;self.error='';self.model=None;self.collection=None
  self.model_path=Path(os.environ.get('LIBRARY_MODEL_PATH',str(Path.home()/'seekdb-labs/models/bge-small-zh-v1.5')))
 def initialize(self):
  import torch
  torch.set_num_threads(1)
  try:torch.set_num_interop_threads(1)
  except RuntimeError:pass
  from sentence_transformers import SentenceTransformer
  from pyseekdb import HNSWConfiguration
  if not self.model_path.exists():raise RuntimeError('找不到原实验 BGE 模型：'+str(self.model_path))
  self.model=SentenceTransformer(str(self.model_path),device='cpu',local_files_only=True)
  if self.model.get_sentence_embedding_dimension()!=512:raise RuntimeError('需要实验3所用 512 维 bge-small-zh-v1.5 模型')
  with self.lock:
   if self.client.has_collection('library_book_vectors'):
    self.collection=self.client.get_collection(name='library_book_vectors',embedding_function=None)
   else:self.collection=self.client.create_collection(name='library_book_vectors',configuration=HNSWConfiguration(dimension=512,distance='l2'),embedding_function=None)
   if self.collection.dimension!=512:raise RuntimeError('现有图书向量 Collection 维度不是512')
   self.ready=True;self.error=''
 def sync(self):
  if not self.ready:raise Problem('语义检索尚未就绪：'+self.error,503)
  failures=[]
  with self.lock:
   jobs=self.lib.db.rows('SELECT * FROM search_outbox ORDER BY book_id')
   books={b['id']:b for b in self.lib.catalog({'role':'admin'})}
   for job in jobs:
    book=books.get(job['book_id'])
    try:
     if book is None:self.collection.delete(ids=[job['book_id']])
     else:
      vector=self.model.encode([book['search_text']],normalize_embeddings=True,convert_to_numpy=True).astype('float32')[0].tolist()
      self.collection.upsert(ids=[book['id']],documents=[book['search_text']],metadatas=[{'book_id':book['id'],'revision':book['revision'],'public':book['is_public'],'category':book['category_name'],'material_type':book.get('material_type','book')}],embeddings=[vector])
     self.collection.refresh_index()
     with self.lib.db.transaction():
      current=self.lib.entity('books',job['book_id'])
      if current['revision']==job['revision']:
       self.lib.db.run('UPDATE books SET indexed_revision=? WHERE id=?',(job['revision'],job['book_id']))
       self.lib.db.run('DELETE FROM search_outbox WHERE book_id=? AND revision=?',(job['book_id'],job['revision']))
    except Exception as e:
     failures.append(str(e));self.lib.db.run('UPDATE search_outbox SET attempts=attempts+1,last_error=? WHERE book_id=?',(str(e)[:1000],job['book_id']))
   self.error='；'.join(failures)[:1000]
  return self.status()
 def status(self):
  return {'ready':self.ready,'error':self.error,'pending':self.lib.db.one('SELECT COUNT(*) AS n FROM search_outbox')['n'],'engine':'SeekDB HNSW / BGE-small-zh-v1.5 / 512维 / L2'}
 def search(self,actor,query,category='',available=False,top_k=5,similar_id=None,material_type=''):
  if not self.ready:raise Problem('中文找书正在初始化，请稍后重试',503)
  with self.lock,self.lib.db.lock:
   
   
   visible=self.lib.catalog(actor,category=category,available=available,material_type=material_type)
   intent=interpret(query if not similar_id else '',visible=visible,category=category,
                    available=available,material_type=material_type)
   books={b['id']:b for b in visible if accepts(b,intent)}
   result={'items':[],'query':query,'engine':'SeekDB HNSW + BM25','pending':self.status()['pending'],'filters':intent['labels'],
           'message':'未找到相关馆藏，请尝试其他关键词或调整分类。','suggestions':[]}
   result['unsupported']=intent['unsupported']
   result['unparsed']=intent['unknown']
   result['constraint_state']=intent['constraint_state']
   if not books:
    if intent['constraint_state']=='unknown':
     result['message']='无法确认排除条件，请明确指定题材、作者或书名。'
    if intent['unsupported']:
     result['message']='馆藏未记录可核验的语言、版本或载体信息，无法确认：'+'、'.join(intent['unsupported'])
    return result
   if similar_id:
    b=self.lib.book_detail(actor,similar_id);encoded=b['search_text']
   else:encoded='为这个句子生成表示以用于检索相关文章：'+intent['positive']
   vec=self.model.encode([encoded],normalize_embeddings=True,convert_to_numpy=True).astype('float32')[0].tolist()
   count=self.collection.count()
   if not count:return result
   conditions=[]
   if actor['role']!='admin':conditions.append({'public':{'$eq':1}})
   
   if category:conditions.append({'category':{'$in':[category]}})
   if material_type:conditions.append({'material_type':{'$eq':material_type}})
   kwargs={'where':{'$and':conditions} if len(conditions)>1 else conditions[0]} if conditions else {}
   results=self.collection.query(query_embeddings=vec,n_results=min(count,max(80,top_k*8)),include=['metadatas','distances'],**kwargs)
   relevance=Relevance(query,list(books.values()),intent) if not similar_id else None
   candidates=[]
   items=[]
   for i,book_id in enumerate(results['ids'][0]):
    b=books.get(book_id);meta=results['metadatas'][0][i]
    if not b or book_id==similar_id or b['indexed_revision']!=b['revision'] or int(meta.get('revision',-1))!=b['revision']:continue
    distance=float(results['distances'][0][i])
    if similar_id:
     if distance<=1.02:
      items.append(dict(b,distance=distance,relevance_score=1-distance*distance/2,match_reasons=['内容主题相近']))
    else:
     candidates.append(relevance.assess(b,distance))
   if not similar_id:
    selected,base_floor=select(candidates,selection_mode(intent))
    items=[candidate.item() for candidate in selected[:top_k]]
   elif items:
    items.sort(key=lambda b:(-b['relevance_score'],b['title']))
    floor=items[0]['relevance_score']-.20
    items=[b for b in items if b['relevance_score']>=floor][:top_k]
   result['items']=items
   if items:result['message']=''
   else:
    
    
    result['suggestions']=['试试更具体的书名或作者，例如“余华”或“平凡的世界”。',
                           '主题查询可加入场景词，例如“废材逆袭成长小说”或“人工智能伦理”。',
                           '也可以先选择“图书 / 期刊杂志”或分类，再提交查询。']
   return result
 def start(self):
  def loop():
   while not self.stopping:
    try:
     if not self.ready:self.initialize()
     self.sync()
    except Exception as e:
     self.error=str(e);traceback.print_exc()
    self.event.wait(5);self.event.clear()
  self.thread=threading.Thread(target=loop,name='seekdb-index-outbox',daemon=True);self.thread.start()
 def stop(self):self.stopping=True;self.event.set()
