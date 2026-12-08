import math,re
from collections import Counter

GENRES = [
    (('中国文学',), {'中国文学'}),
    (('外国文学',), {'外国文学'}),
    (('中国古典名著',), {'中国文学'}),
    (('玄幻','斗气','武魂'), {'幻想小说'}),
    (('仙侠','修仙','修真'), {'幻想小说'}),
    (('武侠','武林'), {'幻想小说'}),
    (('奇幻','魔法'), {'幻想小说'}),
    (('科幻','科学幻想'), {'科幻文学','科幻期刊'}),
    (('悬疑','推理','侦探','破案'), {'悬疑推理'}),
    (('言情','爱情小说','恋爱小说'), {'中国文学'}),
    (('中国古典','古典名著','四大名著'), {'中国文学'}),
    (('外国名著','世界名著'), {'外国文学','科幻文学','儿童文学'}),
    (('历史小说',), {'历史社会','中国文学','外国文学'}),
    (('散文','随笔'), {'散文随笔','文学期刊'}),
    (('诗词','唐诗','宋词','诗歌'), {'诗词文学','文学期刊'}),
    (('儿童','童话'), {'儿童文学','外国文学'}),
    (('菜谱','烹饪','做菜','美食'), {'生活美食'}),
    (('都市小说',), {'都市小说'}),
    (('恐怖小说','恐怖故事'), {'恐怖小说'}),
    (('军事小说',), {'军事小说'}),
    (('网游小说',), {'网游小说'}),
]
DOMAINS = [
    (('计算机','编程','程序设计','软件','写代码'), {'计算机技术','计算机期刊','人工智能'}),
    (('地理','旅行'), {'地理旅行','地理期刊'}),
    (('科普','自然科学'), {'自然科学','科普期刊'}),
    (('体育','跑步','健身'), {'体育健康','体育期刊'}),
    (('摄影','美术','绘画','艺术'), {'艺术设计','艺术期刊'}),
]
FICTION = {'幻想小说','科幻文学','科幻期刊','悬疑推理','中国文学','外国文学','历史社会'}
HISTORICAL_FICTION = {'长安十二时辰','琅琊榜'}
STOP = ('有没有','给我','推荐','想找','想看','想读','我想','一些','一本','几本','有关','关于','方面',
        '什么','适合','相关','内容','请问','可以','有没有','不要','而不是','不是','图书','书籍','书','阅读','的','与','和','以及','或者','或是','或者',
        '好看的','好看','精彩','热门','畅销','帮我找','帮我','找点','看点','读点','找几本','一部','几部','几篇','一些','几本','类','主题')
EXPANSIONS = [('废材逆袭','逆袭 成长 奋斗 崛起 逆境 热血 从弱到强'),
              ('逆袭','成长 奋斗 崛起 逆境'),('从弱到强','成长 奋斗 崛起'),
              ('热血成长','成长 奋斗 热血 冒险'),('励志小说','成长 奋斗 人生'),
              ('写程序','编程 程序设计'),('写代码','编程 程序设计'),('刚开始','入门 初学者'),
              ('零基础','入门 初学者'),('破案','侦探 推理'),('太空','宇宙 星际'),
              ('人际关系','沟通 心理'),('机器会思考','人工智能 机器人'),('入门','基础 初学者')]
SUBJECTS = [
    (('数据库','sql'),('数据库','sql','事务')),
    (('python',),('python',)),
    (('javascript',),('javascript',)),
    (('人工智能','机器人','仿生人'),('人工智能','机器人','仿生人')),
    (('人际关系','沟通技巧'),('人际关系','沟通','心理')),
]

def norm(value):return re.sub(r'[^a-z0-9\u4e00-\u9fff]+','',value.lower())

def is_fiction(book):
    if book.get('material_type')=='journal':return False
    category=book.get('category_name','')
    if category in FICTION and category!='历史社会':return True
    if '小说' in category:return True
    return category=='历史社会' and book.get('title') in HISTORICAL_FICTION

def grams(value):
    value=norm(value)
    return [value[i:i+2] for i in range(max(0,len(value)-1))] or ([value] if value else [])

def interpret(query):
    lowered=query.lower();positive=lowered
    excluded=set()
    for aliases,categories in GENRES+DOMAINS:
        for alias in aliases:
            pattern=r'(?:不要|排除|不想看|不看|不包含|而不是|不是)\s*'+re.escape(alias)+r'(?:小说|类)?'
            if re.search(pattern,positive):
                excluded.update(categories);positive=re.sub(pattern,'',positive)
    groups=[];labels=[];consumed=[];genre_filters=[]
    for aliases,categories in GENRES:
        matched=[a for a in aliases if a in positive]
        if matched:
            groups.append(set(categories));labels.append(matched[0]);consumed+=matched
            if categories=={'幻想小说'}:genre_filters.append(matched)
            if any(a in ('言情','爱情小说','恋爱小说') for a in matched):genre_filters.append(('言情','爱情','恋爱'))
            if any(a in ('中国古典名著','中国古典','古典名著','四大名著') for a in matched):genre_filters.append(('古典','四大名著'))
    
    
    journal=bool(re.search(r'杂志|期刊|月刊|周刊',positive))
    if journal:
        for aliases,categories in DOMAINS:
            matched=[a for a in aliases if a in positive]
            if matched:groups.append(set(categories));labels.append(matched[0]);consumed+=matched
    union=bool(re.search(r'或者|或是|\b或者\b|或',positive))
    allowed=None
    for group in groups:allowed=group if allowed is None else (allowed|group if union else allowed&group)
    novel='小说' in positive and not journal
    classic=bool(re.search(r'名著|经典文学|四大名著',positive))
    if novel:allowed=FICTION if allowed is None else allowed&FICTION
    if classic:labels.append('名著')
    core=positive
    for alias in sorted(consumed+['杂志','期刊','月刊','周刊','四大名著','名著','经典文学','小说'],key=len,reverse=True):core=core.replace(alias,'')
    core=re.sub(r'(?:想|要)?[看读找][点些]', '',core)
    for word in sorted(STOP,key=len,reverse=True):core=core.replace(word,'')
    core=norm(core)
    if labels or journal or novel:
        core=re.sub(r'^(?:我|请|想|要|有|看|读|找|点|些)+','',core)
        core=re.sub(r'(?:吗|呢|吧|一下|点|些)+$','',core)
    required=[terms for aliases,terms in SUBJECTS if any(alias in positive for alias in aliases)]
    expansions=[]
    for phrase, expansion in EXPANSIONS:
        if phrase in positive: expansions.extend(expansion.split())
    labels = list(dict.fromkeys(labels + (['小说'] if novel else []) + (['期刊杂志'] if journal else [])))
    return {'allowed':allowed,'excluded':excluded,'journal':journal,'novel':novel,'classic':classic,'required_subjects':required,'genre_filters':genre_filters,
            'core':core,'topic_expansions':expansions,'facet_only':not core and bool(labels or journal or novel),'four_classics':'四大名著' in positive,'labels':labels}

def accepts(book,intent):
    category=book['category_name']
    if intent['allowed'] is not None and category not in intent['allowed']:return False
    if category in intent['excluded']:return False
    if intent['journal'] and book.get('material_type')!='journal':return False
    if intent['novel'] and not is_fiction(book):return False
    if intent['classic'] and not any(w in book['topics'] for w in ('名著','经典')):return False
    if intent['four_classics'] and '四大名著' not in book['topics']:return False
    subject_text=(book['title']+' '+book['category_name']+' '+book['topics']+' '+book['summary']).lower()
    normalized_subject=norm(subject_text)
    normalized_genre=norm(book['title']+' '+book['category_name']+' '+book['topics'])
    if any(not any(norm(term) in normalized_genre for term in group) for group in intent.get('genre_filters',[])):return False
    if any(not any(term in subject_text for term in group) for group in intent['required_subjects']):return False
    return True

class Relevance:
    def __init__(self,query,books,intent):
        self.query=norm(query);self.intent=intent
        self.expanded=query
        for phrase,expansion in EXPANSIONS:
            if phrase in query:self.expanded+=' '+expansion
        self.terms=Counter(grams(self.expanded))
        self.core_terms=set(grams(intent['core']+' '+' '.join(intent.get('topic_expansions',[]))))
        self.fields={}
        self.documents={}
        for book in books:
            fields={
                'title':Counter(grams(book['title'])),
                'authors':Counter(grams(' '.join(book['authors']))),
                'category':Counter(grams(book['category_name'])),
                'topics':Counter(grams(book['topics'])),
                'summary':Counter(grams(book['summary']))
            }
            self.fields[book['id']]=fields
            combined=Counter()
            for field in fields.values():combined.update(field)
            self.documents[book['id']]=combined
        self.df=Counter()
        for document in self.documents.values():self.df.update(document.keys())
        self.n=max(1,len(books))
        self.avg=sum(sum(document.values()) for document in self.documents.values())/self.n or 1
        self.author_ids={b['id'] for b in books if any(self.query in norm(a) or norm(a) in self.query for a in b['authors'])}
        self.author_prefix_ids={b['id'] for b in books if any(norm(a).startswith(self.query) for a in b['authors'])}
        self.title_contains_ids={b['id'] for b in books if self.query and self.query in norm(b['title'])}
        self.single_cjk=len(self.query)==1 and 0x4e00<=ord(self.query)<=0x9fff
        self.named_character_ids=set()
        if self.single_cjk:
            marker=re.compile(r'(?:主角|主人公|人物|男主|女主)(?:[^，。；]{0,5})?'+re.escape(self.query)+r'[\u4e00-\u9fff]{0,2}|'+re.escape(self.query)+r'[\u4e00-\u9fff]{1,2}(?:是|为)?(?:主角|主人公|人物)')
            self.named_character_ids={b['id'] for b in books if marker.search(b['topics']+' '+b['summary'])}
        self.content_contains_ids={b['id'] for b in books if self.query and (self.query in norm(b['topics']+' '+b['summary']) if not self.single_cjk else b['id'] in self.named_character_ids)}
        self.exact_ids={b['id'] for b in books if self.query and (self.query==norm(b['isbn']) or (len(self.query)>=2 and (self.query in norm(b['title']) or norm(b['title']) in self.query)))}
        self.specific_author_query=len(self.query)>=2 and any(self.query in norm(a) for b in books for a in b['authors'])

    def evaluate(self,book,distance):
        book_id=book['id'];fields=self.fields[book_id];title=norm(book['title'])
        exact=bool(self.query and (self.query==norm(book['isbn']) or (len(self.query)>=2 and (self.query in title or title in self.query))))
        title_terms=bool(self.intent['core'] and (norm(self.intent['core']) in title or title in norm(self.intent['core'])))
        author=book_id in self.author_ids
        if self.single_cjk and not (author or book_id in self.title_contains_ids or book_id in self.content_contains_ids):return None
        if self.exact_ids and book_id not in self.exact_ids:return None
        if self.specific_author_query and book_id not in self.author_ids:return None
        cosine=max(-1,min(1,1-distance*distance/2))
        overlaps={name:(len(self.core_terms&field.keys())/max(1,len(self.core_terms)) if self.core_terms else 0) for name,field in fields.items()}
        field_score=.32*overlaps['title']+.30*overlaps['authors']+.10*overlaps['category']+.16*overlaps['topics']+.12*overlaps['summary']
        bm25=0.0;document=self.documents[book_id];length=sum(document.values())
        for term in self.terms:
            freq=document.get(term,0)
            if freq:
                idf=math.log(1+(self.n-self.df[term]+0.5)/(self.df[term]+0.5))
                bm25+=idf*freq*2.2/(freq+1.2*(0.25+0.75*length/self.avg))
        lexical=1-math.exp(-bm25/12)
        has_field_evidence=field_score>0 or book_id in self.content_contains_ids
        if not (exact or author or book_id in self.title_contains_ids or title_terms or self.intent['facet_only'] or has_field_evidence) and cosine<.35:return None
        if self.intent['core'] and not (exact or author or book_id in self.title_contains_ids or title_terms or has_field_evidence) and cosine<.48:return None
        score=.50*cosine+.18*lexical+.32*field_score
        if exact:score+=5.0
        elif book_id in self.author_prefix_ids:score+=3.4
        elif author:score+=2.8
        elif book_id in self.title_contains_ids:score+=2.0
        elif title_terms:score+=.8
        elif book_id in self.content_contains_ids:score+=1.3
        elif overlaps['topics'] or overlaps['summary']:score+=.15
        reasons=[]
        if exact:reasons.append('书名或编号精确匹配')
        elif book_id in self.author_prefix_ids:reasons.append('作者姓名或姓氏匹配')
        elif author:reasons.append('作者匹配')
        elif book_id in self.title_contains_ids:reasons.append('书名包含关键词')
        elif title_terms:reasons.append('书名关键词匹配')
        elif book_id in self.content_contains_ids:reasons.append('简介或主题中的人物线索匹配')
        if overlaps['topics'] or overlaps['summary']:reasons.append('主题或简介相关')
        if self.intent['labels']:reasons.append('、'.join(self.intent['labels'])+'分类匹配')
        if not reasons:reasons.append('语义相近')
        return score,reasons




