"""Small catalog query grammar. Expressions are JSON data, never executable text."""
import re

from literal_match import direct_key

# These are evidence aliases, not a mapping from a genre to one main category.
GENRES = (
    ("玄幻", "斗气", "武魂"), ("仙侠", "修仙", "修真"), ("武侠", "武林"),
    ("奇幻", "魔法"), ("科幻", "科学幻想"), ("悬疑推理", "悬疑", "推理", "侦探", "破案"),
    ("爱情", "言情", "恋爱"), ("散文", "随笔"), ("诗词", "诗歌", "唐诗", "宋词"),
    ("中国古典名著", "古典名著", "四大名著"), ("名著", "经典文学"),
    ("历史",), ("都市",), ("恐怖",), ("军事",), ("网游",), ("童话", "儿童"),
)
DOMAINS = (("计算机", "软件开发", "编程", "软件", "写代码"), ("科普", "自然科学"),
           ("地理", "旅行"), ("体育", "健身", "跑步"), ("艺术", "摄影", "绘画", "美术"))
TOPICS = (("人工智能", "机器人", "仿生人"), ("数据库",), ("sql",), ("python",),
          ("javascript",), ("人际关系", "沟通技巧"), ("事务",))
ALIASES = {word: group for group in GENRES + DOMAINS + TOPICS for word in group}
WORDS = re.compile("|".join(r"(?<![a-z0-9])" + word + r"(?![a-z0-9])" if word.isascii() else word
                            for word in sorted(ALIASES, key=len, reverse=True)), re.I)
ISSUE = re.compile(r"(?:(\d{4})\s*年\s*)?第\s*(\d+)\s*期")
UNSUPPORTED = re.compile(
    r"(?:英|法|德|日|韩|俄|西班牙|意大利|葡萄牙|中)(?:语|文)(?=版|原版|译本|有声|音频|电子|纸质|$)"
    r"|有声(?:版|书)|音频版|电子(?:版|书)|纸质版|精装(?:版|本)?|平装(?:版|本)?"
    r"|(?:语言|语种|版本|载体)\s*(?:为|是|[:：])\s*\S+"
    r"|(?:修订|增订|原文|双语|影印|简体|繁体|原|翻译|第[一二三四五六七八九十\d]+)版|译本")
SOFT = re.compile(r"最好|偏好|优先|尽量|类似|像.+一样|如果有|更喜欢|也行|更好")
# "不是很熟悉…" describes the reader's background, not an exclusion.
BACKGROUND = re.compile(r"^(?:我)?不是\s*(?:太|很|特别|非常|那么)?(?:了解|熟悉|懂|清楚|明白)")
NEG = r"不要|排除|不想看|不看|不包含|不包括|不含|而不是|不是|不带|别推荐|(?<![a-z])not(?![a-z])"
TOKEN = re.compile(r"《[^》]*》|[()（）,，;；。]|或者|或是|或|以及|并且|同时|而且|且|又(?=讲|是|带|有|涉及)"
                   r"|[和与]|(?<![a-z])(?:and|or)(?![a-z])|" + NEG, re.I)
TYPE = re.compile(r"小说|杂志|期刊|月刊|周刊")
FIELD = re.compile(r"(?:作者|书名|分类|主题|题材)\s*(?:为|是|[:：])\s*(.+)")


def atom(field, value):
    return {"field": field, "value": value}


def combine(op, nodes):
    parts = [n for n in nodes if n]
    if not parts:
        return None
    return parts[0] if len(parts) == 1 and op != "not" else {"op": op, "args": parts}


def separators(text):
    """Operators at the current depth only. Quoted titles are opaque."""
    depth = 0
    for m in TOKEN.finditer(text):
        token = m.group().lower()
        if token.startswith("《"):
            continue
        if token in "(（":
            depth += 1
        elif token in ")）":
            depth -= 1
        elif depth == 0:
            if token in ",，;；。":
                kind = "clause"
            elif token in ("或", "或者", "或是", "or"):
                kind = "or"
            elif re.fullmatch(NEG, token, re.I):
                kind = "not"
            else:
                kind = "and"
            yield kind, m


class Parser:
    def __init__(self, visible):
        self.authors = {a for b in visible for a in b.get("authors", []) if len(a) > 1}
        self.titles = {b["title"] for b in visible}
        self.serials = {b["title"].split(" · ")[0] for b in visible if b.get("material_type") == "journal"}
        self.unknown = []
        self.preferences = []
        self.unsupported = []
        self.consumed = []
        self.negative = []
        self.soft_negative = []
        self.residual = []
        self.unknown_constraints = []

    def parse(self, text, negated=False):
        text = text.strip()
        if not text:
            return None
        if (text in self.titles and not ISSUE.search(text)) or re.fullmatch(r"《[^》]+》", text):
            return atom("title", text.strip("《》"))
        if text in self.authors:
            return atom("author", text)
        ops = list(separators(text))
        if not ops and text.startswith(("(", "（")):
            group = re.fullmatch(r"[（(](.+)[)）](小说|期刊|杂志)?", text)
            if group:
                body = self.parse(group[1], negated)
                return combine("and", [body, format_node(group[2])]) if group[2] else body
        if not negated and not any(k == 'clause' for k, _ in ops):
            if BACKGROUND.match(text) and all(k != 'not' or m.group() == '不是' for k, m in ops):
                self.residual.append(text)
                return None
            # A soft marker immediately governing a negation has no hard NOT
            # and must not boost the unwanted topic in the positive query.
            for kind, marker in ops:
                if kind != 'not':
                    continue
                prefix = text[:marker.start()].rstrip()
                soft = next((m for m in SOFT.finditer(prefix) if m.end() == len(prefix)), None)
                if soft:
                    fragment = text[soft.start():]
                    self.preferences.append(fragment)
                    self.soft_negative.append(fragment)
                    return self.parse(text[:soft.start()])
                break
        # A preference ends at the next independent clause or exclusion. Keep
        # conjunctions inside the preference out of the required expression.
        if not negated and not any(k in ('clause', 'not') for k, _ in ops):
            opaque = re.sub(r"《[^》]*》", lambda m: " " * len(m.group()), text)
            soft = SOFT.search(opaque)
            if soft and not re.search(r'[（(]', opaque[:soft.start()]):
                self.preferences.append(text[soft.start():])
                return self.parse(text[:soft.start()], negated)
        # Commas delimit independent clauses. A Chinese exclusion scopes over
        # its following list up to the next clause. Explicit NOT binds tightly.
        for kind in ("clause", "or", "and"):
            if kind == "or" and ops and ops[0][0] == "not":
                marker = ops[0][1]
                if marker.start():
                    # A trailing exclusion can itself contain an OR list.
                    before = text[:marker.start()].rstrip("但 ")
                    return combine("and", [self.parse(before, negated),
                                           self.parse(text[marker.start():], negated)])
                if marker.group().lower() != "not" or not any(k in ("and", "or") for k, _ in ops):
                    if not negated:
                        self.negative.append(text)
                    child = self.parse(text[marker.end():], not negated)
                    if child is None:
                        self.unknown.append(text)
                        self.unknown_constraints.append(text)
                        child = atom("unknown", text)
                    return combine("not", [child])
            cuts = [m for k, m in ops if k == kind]
            if not cuts:
                continue
            pieces = [text[i:j].strip() for i, j in zip(
                [0] + [m.end() for m in cuts], [m.start() for m in cuts] + [len(text)])]
            if kind == "and" and re.match(r"^既讲", text) and all(
                    re.match(r"^(既)?讲", p) for p in pieces):
                pieces = [re.sub(r"^(既)?讲\s*", "主题：", re.sub(r"的书$", "", p)) for p in pieces]
            parts = [self.parse(p, negated) for p in pieces]
            if kind == "or":
                if not all(parts):
                    # Never turn an unknown alternative into a mandatory known one.
                    self.unknown.append(text)
                    return None
                result = combine("or", parts)
                # Shared trailing format in e.g. “散文或科普杂志”.
                if not any(TYPE.search(p) for p in pieces[:-1]):
                    tail = TYPE.search(pieces[-1])
                    if (tail and tail.start() > 0 and tail.end() == len(pieces[-1])
                            and not re.search(NEG, pieces[-1], re.I)):
                        result = combine("and", [result, format_node(tail.group())])
                return result
            if negated and kind == "and" and all(m.group() in ("和", "与", "以及") for m in cuts):
                return combine("or", parts)
            return combine("and", parts)
        return self.leaf(text, negated)

    def leaf(self, text, negated):
        nodes = []
        for title in re.findall(r"《([^》]+)》", text):
            nodes.append(atom("title", title))
        text = re.sub(r"《[^》]+》", "", text)
        field = FIELD.fullmatch(text)
        if field:
            key, value = text[:2], field[1].strip()
            return atom({"作者": "author", "书名": "title", "分类": "category",
                         "主题": "topic", "题材": "genre"}[key], value)
        for m in UNSUPPORTED.finditer(text):
            self.unsupported.append(m.group())
            nodes.append(atom("unsupported", m.group()))
        for year, number in ISSUE.findall(text):
            nodes.append(atom("issue", [int(year) if year else None, int(number)]))
            serial = next((s for s in sorted(self.serials, key=len, reverse=True) if s in text), None)
            if serial:
                nodes.append(atom("title", serial))
                text = text.replace(serial, "")
        for match in TYPE.finditer(text):
            nodes.append(format_node(match.group()))
            if not negated:
                self.consumed.append(match.group())
        for name in sorted(self.authors):
            if name + "的" in text or text == "作者" + name:
                nodes.append(atom("author", name))
        for category in ("中国文学", "外国文学"):
            if category in text:
                nodes.append(atom("category", category))
                if not negated:
                    self.consumed.append(category)
        for m in WORDS.finditer(text):
            word = m.group().lower()
            group = ALIASES[word]
            if group in GENRES:
                if not negated and not (TYPE.search(text) or re.search(
                        r"题材|类型|名著|经典文学|故事|只要|必须", text) or text.endswith(word)):
                    continue
                if word in ("历史", "都市", "军事", "恐怖", "网游") and not (
                        negated or text == word or text[m.end():].startswith("小说")):
                    continue
                nodes.append(atom("genre", word))
                if not negated:
                    self.consumed.append(word)
            elif group in DOMAINS:
                if negated or TYPE.search(text) or text.endswith(word):
                    nodes.append(atom("domain", word))
                    if not negated:
                        self.consumed.append(word)
            elif negated or word in ("python", "javascript", "sql") or re.search(
                    r"题材|主题|必须|只要|包含", text) or text.lower() == word:
                nodes.append(atom("topic", word))
        # Only a fully accounted-for phrase can be negated or treated as a
        # completed filter. Keep free descriptions for positive semantic search.
        rest = ISSUE.sub("", TYPE.sub("", text))
        for node in nodes:
            if node["field"] in ("genre", "domain", "topic", "author", "category", "unsupported"):
                rest = re.sub(re.escape(node["value"]), "", rest, flags=re.I)
        rest = re.sub(r"能借的|可借的|有库存的|题材|类型|主题|的书|既是|带有|[的带有\s·]", "", rest)
        if rest or not nodes:
            self.residual.append(text)
            if not nodes or negated:
                self.unknown.append(text)
            if negated and not any(n["field"] == "unsupported" for n in nodes):
                self.unknown_constraints.append(text)
                return atom("unknown", text)
        return combine("and", nodes)


def format_node(word):
    return atom("format", "novel" if word == "小说" else "journal")


def parse(query, visible, category, available, material_type):
    parser = Parser(visible)
    # Availability is a global restriction, including across OR branches.
    expr = parser.parse(query)
    if re.match(r"^(?:能借的|可借的|有库存的)", query):
        expr = combine("and", [atom("available", True), expr])
    positive = query
    for fragment in parser.negative + parser.soft_negative:
        positive = positive.replace(fragment, "")
    if parser.negative or parser.soft_negative:
        positive = re.sub(r"(?:\bAND\b|并且|以及|和|与|但)\s*$", "", positive.strip(" ，,；;。"), flags=re.I)
        positive = positive.strip(" ，,；;。")
    state = ("unsupported" if parser.unsupported else "unknown" if parser.unknown_constraints
             else "evaluable" if expr or category or available or material_type else "none")
    return dict(expression=expr, positive=positive, negative=parser.negative,
                constraint_state=state, residual=parser.residual, soft_negative=parser.soft_negative,
                filters=dict(category=category, available=available, material_type=material_type),
                unknown=parser.unknown, preferences=parser.preferences, unsupported=parser.unsupported,
                consumed=parser.consumed)


def evaluate(node, book, is_fiction):
    """Three-valued logic: a missing value cannot prove a negated condition."""
    if node is None:
        return True
    if "op" in node:
        values = [evaluate(child, book, is_fiction) for child in node["args"]]
        if node["op"] == "not":
            return None if values[0] is None else not values[0]
        decisive = node["op"] == "or"
        if decisive in values:
            return decisive
        return None if None in values else not decisive

    key, value = node["field"], node["value"]
    if key in ("unknown", "unsupported"):
        return None
    if key == "available":
        return book["available"] > 0 if book.get("available") is not None else None
    if key == "category":
        return book["category_name"] == value if book.get("category_name") else None
    if key == "author":
        return value in book["authors"] if book.get("authors") else None
    if key == "title":
        title = book.get("title")
        if not title:
            return None
        return title == value or (book.get("material_type") == "journal"
                                  and title.split(" · ")[0] == value)
    if key == "format":
        if not book.get("material_type"):
            return None
        return is_fiction(book) if value == "novel" else book["material_type"] == value
    if key == "issue":
        if book.get("material_type") != "journal":
            return False if book.get("material_type") else None
        match = ISSUE.fullmatch((book.get("issue_label") or "").strip())
        year = book.get("publication_year")
        if not match or not year or (match[1] and int(match[1]) != year):
            return None
        return (not value[0] or year == value[0]) and int(match[2]) == value[1]

    aliases = ALIASES.get(value.lower(), (value.lower(),))
    category = book.get("category_name") or ""
    topics = (book.get("topics") or "").lower()
    if key == "genre":
        # Avoid matching 奇幻 via the parent 幻想小说 or using synopsis mentions as genres.
        if value == "四大名著":
            aliases = (value,)
        return any(alias in topics or alias in category for alias in aliases) or (
            False if topics else None)
    fields = [topics, category.lower(), (book.get("title") or "").lower()]
    if key == "topic":
        fields.append((book.get("summary") or "").lower())
    for term in aliases:
        if term.isascii():
            key = direct_key(term)
            if key and any(key in direct_key(field) for field in fields):
                return True
        elif any(term in field for field in fields):
            return True
    return False if topics else None
