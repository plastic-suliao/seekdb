import math,re
from dataclasses import dataclass
from collections import Counter

from query_logic import evaluate, parse
from literal_match import TECH, TOKEN, author_prefix, direct_key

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
def norm(value):return re.sub(r'[^a-z0-9\u4e00-\u9fff]+','',value.lower())

def is_fiction(book):
    if book.get('material_type')=='journal':return False
    category=book.get('category_name','')
    if category in FICTION and category!='历史社会':return True
    if '小说' in category:return True
    return category=='历史社会' and book.get('title') in HISTORICAL_FICTION

# Keep symbols that carry meaning in programming names. The literal matcher
# still ignores ordinary punctuation (notably hyphens in ISBNs).
TECH_NAME = re.compile(TECH)


def tokenize(text):
    """Latin words and Chinese bigrams, never spanning a separator."""
    terms = []
    for run in TOKEN.findall(text.lower()):
        if '\u4e00' <= run[0] <= '\u9fff':
            terms.extend(run[i:i+2] for i in range(len(run)-1))
        else:
            terms.append(run)
    # Retain a standalone CJK query without indexing every isolated character
    # in longer descriptions as a term.
    if not terms and len(norm(text)) == 1:
        return [norm(text)]
    return terms


def literal_key(text):
    # Preserve significant punctuation for technical names, e.g. C# vs C.
    if TECH_NAME.search(text.lower()):
        return ''.join(TOKEN.findall(text.lower()))
    return norm(text)


def interpret(query, *, visible=(), category='', available=False, material_type=''):
    intent = parse(query, visible, category, available, material_type)
    positive = intent['positive'].lower()
    core = positive
    consumed = intent.pop('consumed')
    for word in sorted(consumed + ['四大名著', '名著', '经典文学'], key=len, reverse=True):
        core = core.replace(word, ' ')
    core = re.sub(r'(?:想|要)?[看读找][点些]', ' ', core)
    for word in sorted(STOP, key=len, reverse=True):
        core = core.replace(word, ' ')
    core = core.strip()
    if consumed:
        core = re.sub(r'^(?:我|请|想|要|有|看|读|找|点|些)+', '', core)
        core = re.sub(r'(?:吗|呢|吧|一下|点|些)+$', '', core)
    expansions = [term for phrase, terms in EXPANSIONS if phrase in positive for term in terms.split()]
    core_text = core.strip()
    core = norm(core_text)
    intent.update(core=core, core_text=core_text, topic_expansions=expansions,
                  labels=list(dict.fromkeys(w for w in consumed if w in positive)),
                  facet_only=not core and bool(intent['expression']))
    return intent


def accepts(book, intent):
    filters = intent['filters']
    if filters['category'] and book.get('category_name') != filters['category']:
        return False
    if filters['material_type'] and book.get('material_type') != filters['material_type']:
        return False
    if filters['available'] and not (book.get('available') or 0) > 0:
        return False
    return evaluate(intent['expression'], book, is_fiction) is True


@dataclass(frozen=True)
class Features:
    cosine: float
    bm25: float
    lexical: float
    overlaps: dict
    field_score: float
    isbn_exact: bool
    title_exact: bool
    author_exact: bool
    author_prefix: bool
    author_contains: bool
    author_in_query: bool
    title_contains: bool
    title_in_query: bool
    title_terms: bool
    content_contains: bool
    named_character: bool
    title_contains_multi: bool

    @property
    def title_boost(self):
        # S2.1 awarded the same bonus to bilateral title substrings (length >= 2).
        return self.isbn_exact or self.title_in_query or self.title_contains_multi

    @property
    def author(self):
        return self.author_prefix or self.author_contains or self.author_in_query


@dataclass(frozen=True)
class Candidate:
    book: dict
    distance: float
    features: Features
    base: float
    bonus: float
    reasons: list
    rejection: str | None

    @property
    def score(self):
        return self.base + self.bonus

    def item(self):
        return dict(self.book, distance=self.distance, relevance_score=self.score,
                    match_reasons=self.reasons)


def ranking(f):
    base = .50*f.cosine + .18*f.lexical + .32*f.field_score
    if f.title_boost:
        reason = ('编号精确匹配' if f.isbn_exact else '书名精确匹配' if f.title_exact
                  else '书名包含关键词' if f.title_contains else '查询包含书名')
        return base, 5.0, reason
    if f.author_prefix:
        return base, 3.4, '作者精确匹配' if f.author_exact else '作者前缀匹配'
    if f.author:
        return base, 2.8, '作者包含关键词' if f.author_contains else '查询包含作者姓名'
    if f.title_contains:
        return base, 2.0, '书名包含关键词'
    if f.title_terms:
        return base, .8, '书名关键词匹配'
    if f.content_contains:
        return base, 1.3, '人物线索匹配' if f.named_character else '主题或简介包含关键词'
    return base, 0., None


def selection_mode(intent):
    if intent['constraint_state'] in ('unknown', 'unsupported'):
        return 'unresolved'
    if (intent['constraint_state'] == 'evaluable' and not intent['residual']
            and not intent['preferences'] and not intent['unknown']):
        return 'verified'
    if not intent['preferences'] and 0 < len(literal_key(intent['positive'])) <= 2:
        return 'short'
    return 'semantic'


def protected(candidate, mode):
    # Only called on records already checked by catalog, accepts and index revision.
    f = candidate.features
    if mode == 'verified':
        return True
    if mode == 'unresolved':
        return False
    if f.isbn_exact or f.title_exact or f.author_exact:
        return True
    if mode == 'short':
        return (f.title_contains or f.author_contains or f.named_character
                or (f.content_contains and not candidate.rejection))
    return False


def select(candidates, mode):
    """Choose before ordering. Only the base relevance participates in the floor."""
    eligible = [c for c in candidates if not c.rejection or protected(c, mode)]
    floor = None if mode == 'verified' or not eligible else max(c.base for c in eligible) - .20
    kept = [c for c in eligible if floor is None or c.base >= floor or protected(c, mode)]
    return sorted(kept, key=lambda c: (-c.score, c.book['title'])), floor


class Relevance:
    tokenize = staticmethod(tokenize)
    ranking = staticmethod(ranking)
    literal_key = staticmethod(direct_key)

    def __init__(self,query,books,intent):
        query = intent["positive"]
        self.query = self.literal_key(query)
        self.intent = intent
        self.multi = len(literal_key(query)) >= 2
        self.isbn = norm(query)
        self.expanded=query
        for phrase,expansion in EXPANSIONS:
            if phrase in query:self.expanded+=' '+expansion
        self.terms = Counter(self.tokenize(self.expanded))
        self.core_text = ' '.join([intent['core_text'], *intent['topic_expansions']])
        self.core_terms = set(self.tokenize(self.core_text))
        self.fields={}
        self.documents={}
        for book in books:
            fields={
                'title':Counter(self.tokenize(book['title'])),
                'authors':Counter(self.tokenize(' '.join(book['authors']))),
                'category':Counter(self.tokenize(book['category_name'])),
                'topics':Counter(self.tokenize(book['topics'])),
                'summary':Counter(self.tokenize(book['summary']))
            }
            self.fields[book['id']]=fields
            combined=Counter()
            for field in fields.values():combined.update(field)
            self.documents[book['id']]=combined
        self.df=Counter()
        for document in self.documents.values():self.df.update(document.keys())
        self.n=max(1,len(books))
        self.avg=sum(sum(document.values()) for document in self.documents.values())/self.n or 1
        self.author_ids = set()
        self.author_prefix_ids = set()
        self.specific_author_query = False
        self.title_contains_ids = set()
        if self.query:
            for book in books:
                if self.query in self.literal_key(book['title']):
                    self.title_contains_ids.add(book['id'])
                for raw in book['authors']:
                    name = self.literal_key(raw)
                    prefix = author_prefix(name, self.query)
                    if prefix:
                        self.author_prefix_ids.add(book['id'])
                    if prefix or self.query in name:
                        self.specific_author_query = self.multi
                        self.author_ids.add(book['id'])
                    elif name and name in self.query:
                        self.author_ids.add(book['id'])
        self.single_cjk=len(self.query)==1 and 0x4e00<=ord(self.query)<=0x9fff
        self.named_character_ids=set()
        if self.single_cjk:
            marker=re.compile(r'(?:主角|主人公|人物|男主|女主)(?:[^，。；]{0,5})?'+re.escape(self.query)+r'[\u4e00-\u9fff]{0,2}|'+re.escape(self.query)+r'[\u4e00-\u9fff]{1,2}(?:是|为)?(?:主角|主人公|人物)')
            self.named_character_ids={b['id'] for b in books if marker.search(b['topics']+' '+b['summary'])}
        self.content_contains_ids={b['id'] for b in books if self.query and (any(self.query in self.literal_key(b[field]) for field in ('topics', 'summary')) if not self.single_cjk else b['id'] in self.named_character_ids)}
        self.quoted = set(re.findall(r'《([^》]+)》', query))
        self.exact_ids = {b['id'] for b in books if self.query and (
            self.isbn == norm(b['isbn']) or self.query == self.literal_key(b['title'])
            or b['title'] in self.quoted)}
        self.has_title_match = bool(self.query) and any(
            self.isbn == norm(b['isbn']) or (self.multi and (
                b['id'] in self.title_contains_ids or self.literal_key(b['title']) in self.query))
            for b in books)

    def extract(self, book, distance):
        book_id = book['id']
        fields = self.fields[book_id]
        title = self.literal_key(book['title'])
        authors = [self.literal_key(a) for a in book['authors']]
        core = self.literal_key(self.intent['core_text'])
        q = self.query
        cosine = max(-1, min(1, 1 - distance*distance/2))
        overlaps = {name: len(self.core_terms & field.keys()) / max(1, len(self.core_terms))
                    for name, field in fields.items()}
        field_score = (.32*overlaps['title'] + .30*overlaps['authors'] + .10*overlaps['category']
                       + .16*overlaps['topics'] + .12*overlaps['summary'])
        bm25 = 0.0
        document = self.documents[book_id]
        length = sum(document.values())
        for term in self.terms:
            freq = document.get(term, 0)
            if freq:
                idf = math.log(1 + (self.n - self.df[term] + 0.5)/(self.df[term] + 0.5))
                bm25 += idf*freq*2.2/(freq + 1.2*(0.25 + 0.75*length/self.avg))
        lexical = 1 - math.exp(-bm25/12)
        return Features(
            cosine, bm25, lexical, overlaps, field_score,
            isbn_exact=bool(self.isbn and self.isbn == norm(book['isbn'])),
            title_exact=bool(q and (q == title or book['title'] in self.quoted)),
            author_exact=bool(q and q in authors),
            author_prefix=book_id in self.author_prefix_ids,
            author_contains=bool(q and any(q in a for a in authors)),
            author_in_query=bool(q and any(a and a in q for a in authors)),
            title_contains=book_id in self.title_contains_ids,
            title_contains_multi=self.multi and book_id in self.title_contains_ids,
            title_in_query=self.multi and title in q,
            title_terms=bool(core and (core in title or title in core)),
            content_contains=book_id in self.content_contains_ids,
            named_character=book_id in self.named_character_ids)

    def rejection(self, f):
        if self.single_cjk and not (f.author or f.title_contains or f.content_contains):
            return 'single_without_literal'
        if self.has_title_match and not f.title_boost:
            return 'other_title_or_isbn'
        if self.specific_author_query and not f.author:
            return 'other_author'
        evidence = (f.title_boost or f.author or f.title_contains or f.title_terms
                    or f.field_score > 0 or f.content_contains)
        if not evidence and not self.intent['facet_only'] and f.cosine < .35:
            return 'weak_cosine'
        if not evidence and self.intent['core'] and f.cosine < .48:
            return 'weak_core_cosine'
        return None

    def assess(self, book, distance):
        features = self.extract(book, distance)
        base, bonus, reason = self.ranking(features)
        reasons = [reason] if reason else []
        if features.overlaps['topics'] or features.overlaps['summary']:
            reasons.append('主题或简介相关')
        if self.intent['labels']:
            reasons.append('匹配已识别的检索条件')
        return Candidate(book, distance, features, base, bonus, reasons or ['语义相近'],
                         self.rejection(features))

    def evaluate(self, book, distance):
        # Compatibility for callers evaluating a single record without a result set.
        candidate = self.assess(book, distance)
        return None if candidate.rejection else (candidate.score, candidate.reasons)
