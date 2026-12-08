import json
from datetime import timedelta
from service import now,password_hash,verify_password

def columns(db,table):
    if db.backend=='sqlite':return {r['name'] for r in db.rows('PRAGMA table_info('+table+')')}
    return {r['column_name'] for r in db.rows('SELECT column_name FROM information_schema.columns WHERE table_schema=? AND table_name=?',('smart_library',table))}

def upgrade_schema(db):
    existing=columns(db,'books')
    for name,definition in [('material_type',"VARCHAR(16) NOT NULL DEFAULT 'book'"),
                            ('publication_year','INTEGER NOT NULL DEFAULT 0'),
                            ('issue_label',"VARCHAR(80) NOT NULL DEFAULT ''")]:
        if name not in existing:
            statement='ALTER TABLE books ADD COLUMN '+name+' '+definition
            try:db.run(statement)
            except Exception as e:raise RuntimeError('升级失败：'+statement) from e
    if db.backend=='seekdb':
        for name,clause in [('chk_books_material_type',"material_type IN ('book','journal')"),('chk_books_publication_year','publication_year BETWEEN 0 AND 2100')]:
            if not db.one('SELECT constraint_name FROM information_schema.table_constraints WHERE constraint_schema=? AND table_name=? AND constraint_name=?',('smart_library','books',name)):
                db.run('ALTER TABLE books ADD CONSTRAINT '+name+' CHECK ('+clause+')')
        if not db.one('SELECT index_name FROM information_schema.statistics WHERE table_schema=? AND table_name=? AND index_name=?',('smart_library','copies','uq_copy_book')):
            db.run('CREATE UNIQUE INDEX uq_copy_book ON copies(id,book_id)')
        if not db.one('SELECT constraint_name FROM information_schema.table_constraints WHERE constraint_schema=? AND table_name=? AND constraint_name=?',('smart_library','loans','fk_loan_copy_book')):
            db.run('ALTER TABLE loans ADD CONSTRAINT fk_loan_copy_book FOREIGN KEY(copy_id,book_id) REFERENCES copies(id,book_id)')

def upgrade_data(lib):
    version='2026-12-catalog-search-v3'
    if lib.db.one('SELECT id FROM app_migrations WHERE id=?',(version,)):return
    from catalog_extra import extra_catalog
    admin=lib.db.one("SELECT id FROM users WHERE username='admin'")
    actor=lib.user(admin['id'])
    
    
    with lib.db.transaction():
        for username,old in [('admin','Admin@12345'),('reader','Reader@12345'),('reader2','Reader@12345'),('paused','Reader@12345'),('expired','Reader@12345')]:
            user=lib.db.one('SELECT * FROM users WHERE username=?',(username,))
            if user and verify_password(old,user['password_hash']):
                lib.db.run('UPDATE users SET password_hash=? WHERE id=?',(password_hash('123456'),user['id']))
    
    if not lib.db.one("SELECT id FROM users WHERE username='guest'"):
        lib.save_reader(actor,dict(username='guest',password='123456',name='游客',reader_no='GUEST',phone='',borrow_limit=1,
                                  valid_until='2099-12-31',status='suspended',enabled=1))
    for record in extra_catalog():
        
        if not lib.db.one('SELECT id FROM books WHERE isbn=?',(record['isbn'],)):lib.save_book(actor,record)
    with lib.db.transaction():
        for b in lib.db.rows("SELECT id,topics FROM books WHERE title IN ('红楼梦','西游记','三国演义','水浒传') AND deleted=0"):
            if '四大名著' not in b['topics']:lib.db.run('UPDATE books SET topics=? WHERE id=?',(b['topics']+' 四大名著',b['id']))
        for b in lib.db.rows('SELECT id FROM books WHERE deleted=0'):
            lib.db.run('UPDATE books SET revision=revision+1 WHERE id=?',(b['id'],));lib.queue(b['id'])
        lib.audit(actor,'系统升级',version,{'catalog_added':len(extra_catalog()),'credentials':'built-in defaults simplified','search_version':2})
        lib.db.run('INSERT INTO app_migrations(id,applied_at,details) VALUES(?,?,?)',(version,now(),json.dumps({'catalog':len(extra_catalog())})))


SEARCH_CONTENT = {
 '斗破苍穹':('萧炎从失去修炼能力、遭遇退婚和家族压力开始，重新寻找成长路径。他在药老指导下学习炼药、结识伙伴并面对更强对手。故事围绕自我证明、长期积累和逆境中的选择展开，适合想读热血升级、从低谷成长到强者的玄幻小说。','逆境 逆袭 奋斗 崛起 成长 升级 热血'),
 '斗罗大陆':('唐三来到以武魂和魂师修炼为核心的世界，从求学、组队历练到参与更大的冲突，逐步建立能力与信任。小说写个人成长、伙伴协作和责任选择，适合喜欢学院冒险、团队成长和奇幻战斗的读者。','成长 伙伴 团队 冒险 奋斗'),
 '完美世界':('石昊从少年时期踏入广阔的修炼世界，在族群、秘境和强者交锋中不断寻找自己的来处与道路。故事把个人成长放进神话般的世界设定中，适合关注少年历练、逆境突破和东方幻想冒险的读者。','少年 成长 逆境 突破 奋斗'),
 '凡人修仙传':('韩立出身平凡，凭谨慎、耐心和持续学习进入修仙世界。他在资源有限、风险重重的环境中逐步积累能力，故事着重写普通人如何判断机会、规避风险并坚持自己的目标，适合喜欢慢热修炼与成长过程的读者。','平凡 成长 奋斗 修炼 逆境'),
 '仙逆':('王林由平凡起步，在修行、离别和命运考验中不断改变自己对力量与人生的理解。作品既写修炼体系和冒险，也写选择带来的代价，适合想读主角从弱小走向强大、经历挫折后持续前行的仙侠小说。','平凡 成长 逆境 奋斗 崛起'),
 '射雕英雄传':('郭靖在成长过程中经历师承、江湖历练与家国冲突，黄蓉则以机敏和判断参与其中。小说把个人成长、友情爱情与侠义责任放在南宋背景下展开，适合喜欢传统武侠、人物成长和群像故事的读者。','江湖 成长 奋斗 侠义 选择'),
 '神雕侠侣':('杨过在身世、师承和江湖偏见中寻找自己的位置，并与小龙女共同面对门派规矩和时代冲突。小说以感情经历串联成长与侠义选择，适合关注人物关系、个人坚持和传统武侠世界的读者。','成长 逆境 坚持 江湖 情感'),
 '三体':('作品从一段特殊历史经历引出人类与外星文明的接触，逐步展开科学探索、社会反应和文明存续问题。情节跨越个人命运与宏观历史，适合想读硬科幻、宇宙文明、科技选择及未来社会议题的读者。','科幻 宇宙 文明 科学 社会 未来'),
 '我，机器人':('一组机器人故事通过不同情境讨论机器行为、人工智能规则与人类判断之间的关系。故事既有推理和想象，也提出技术依赖、责任边界与伦理冲突等问题，适合关注机器人、人工智能和科技社会影响的科幻读者。','人工智能 机器人 伦理 未来社会 科幻小说'),
 '流浪地球':('太阳危机迫使人类寻找长期生存方案，地球远航计划把工程挑战、群体协作和文明延续联系在一起。作品以宏大设定呈现个人如何面对集体选择，适合关注宇宙、地球工程和人类未来的科幻读者。','科幻 宇宙 地球 工程 文明 未来'),
 '时间简史':('本书面向一般读者介绍宇宙起源、时空、黑洞和现代物理学中的重要问题。它以问题为线索解释科学家如何建立宇宙模型，适合希望理解基础宇宙学概念、拓展科学视野的读者。','科普 宇宙 物理 黑洞 时间'),
 '万物简史':('本书以通俗叙述串联宇宙、地球、生命和科学发现，说明许多日常认识背后的探索过程。内容兼顾科学史与自然知识，适合希望建立整体科学图景、了解重要发现来龙去脉的读者。','科普 科学史 自然 地球 生命'),
 '数据库系统概论':('本书从数据模型和关系数据库基础讲起，逐步介绍 SQL、关系规范化、数据库设计、事务与安全性。章节适合课程学习和概念复习，可帮助读者把表结构、查询语句和数据一致性问题联系起来。','数据库 入门 SQL 关系模型 规范化 事务'),
 '数据库系统概念':('本书系统讨论关系模型、SQL、实体联系设计、索引、事务处理和并发控制，并延伸到查询优化与恢复。适合需要深入理解数据库原理、比较设计方案并练习关系数据库建模的读者。','数据库 SQL ER图 索引 事务 并发'),
 'Python编程：从入门到实践':('本书从 Python 基础语法开始，通过列表、字典、函数、文件处理和异常等内容逐步构建编程能力，并以项目练习连接知识点。适合初学者建立动手习惯，也适合复习常用语言特性。','Python 编程 入门 初学者 项目 实践'),
 '活着':('小说通过福贵一生的经历呈现家庭变故、时代变化和普通人的生存处境。叙事关注人在失去与困境中的选择，也呈现亲情、苦难和生命韧性，适合希望阅读现实题材与人生经验的读者。','中国文学 小说 人生 家庭 苦难 坚韧'),
 '平凡的世界':('作品以孙少安、孙少平等人的生活经历为线索，描写城乡变化背景下的劳动、求学、家庭和个人选择。小说关注普通人如何面对资源限制并争取成长，适合想读奋斗经历、青年成长和现实生活的读者。','中国文学 小说 奋斗 成长 现实 逆境'),
 '骆驼祥子':('小说描写祥子在城市中以劳动谋生、追求稳定生活，却不断受到环境和际遇冲击的经历。作品呈现个人愿望与社会处境之间的张力，适合关注旧北京生活、劳动者命运和现实主义文学的读者。','中国文学 小说 城市 劳动 现实 人生'),
 '百年孤独':('小说围绕布恩迪亚家族数代人的兴衰展开，将个人关系、地方历史和社会变迁交织在马孔多的叙事空间中。作品以魔幻现实主义风格处理记忆、孤独与循环，适合喜欢家族史和文学象征的读者。','外国文学 小说 家族 历史 魔幻现实主义'),
 '解忧杂货店':('不同人物把困惑写进一家杂货店并收到回信，多个年代的经历由此相连。小说以选择、责任和人与人之间的理解为主线，适合喜欢温暖叙事、生活困惑和多人物故事的读者。','外国文学 小说 人生 选择 治愈 人际关系'),
 '红楼梦':('小说以贾府兴衰为背景，通过宝玉、黛玉、宝钗等人物的关系与日常生活，呈现家族制度、情感选择和社会礼法之间的张力。适合关注古典小说人物群像、家族生活和传统文化的读者。','中国古典名著 家族 人物群像 情感 礼法 经典'),
 '西游记':('唐僧师徒踏上西行取经之路，沿途的妖怪、考验和伙伴冲突构成连续冒险。小说融合神话想象、人物成长和讽喻意味，适合喜欢古典神魔故事、团队历险及传统文学的读者。','中国古典名著 神话 冒险 团队 成长 经典'),
 '三国演义':('小说以东汉末年至三国鼎立为历史背景，通过战争、联盟和人物抉择描绘政权更替。作品适合关注历史演义、军事谋略、群雄关系和传统叙事的读者，也可用于观察文学如何重塑历史人物。','中国古典名著 历史 战争 谋略 人物群像 经典'),
 '水浒传':('作品围绕梁山人物的聚散经历展开，描写个人遭遇、官府秩序和群体反抗之间的冲突。众多人物各有性格与选择，适合关注古典小说群像、江湖义气和社会处境的读者。','中国古典名著 江湖 群像 社会 义气 经典'),
 '机器学习':('本书介绍监督学习、决策树、支持向量机、神经网络、聚类和模型评估等经典方法，并讨论算法适用条件。适合具备基础数学知识、希望系统理解机器学习原理和常用模型的读者。','人工智能 机器学习 算法 分类 聚类 模型评估'),
 '深度学习':('本书从数学基础逐步进入神经网络、优化、卷积网络、序列模型等内容，帮助读者理解深度学习模型的组成与训练思路。适合有一定线性代数和概率基础、需要深入学习神经网络的读者。','人工智能 深度学习 神经网络 数学 优化 模型'),
 '人类简史':('本书从认知革命、农业革命和科学革命等历史转折出发，讨论人类如何形成大规模合作、社会制度和共同信念。适合希望从宏观视角了解人类文明变迁并思考历史与现代社会联系的读者。','历史 人类 文明 社会 文化 制度'),
 '未来简史':('本书讨论生物技术、人工智能和数据技术可能带来的社会变化，关注技术发展与人类目标、权力结构和日常生活的关系。适合关注科技伦理、人工智能影响和未来社会议题的读者。','未来 人工智能 科技 社会 伦理 大数据'),
 '被讨厌的勇气':('作者以对话方式介绍阿德勒心理学，围绕自我接纳、课题分离和人际关系展开讨论。内容适合希望梳理他人评价与自我选择关系、改善沟通方式并理解心理学通俗观点的读者。','心理学 人际关系 自我成长 沟通 评价 勇气'),
 '围城':('小说通过方鸿渐的求学、工作、婚恋和社交经历，以幽默讽刺观察知识分子生活及社会关系。人物在选择与期待之间反复摇摆，适合关注现代文学、婚姻议题和语言讽刺的读者。','中国文学 小说 现代 讽刺 婚姻 知识分子'),
 '许三观卖血记':('小说写许三观为家庭生计多次卖血的经历，通过个人选择串联家庭关系、生活压力和时代变化。作品关注普通人的尊严与责任，适合阅读现实题材、家庭故事和生命韧性的读者。','中国文学 小说 家庭 生活 责任 坚韧'),
 '海底两万里':('阿龙纳斯教授等人乘坐鹦鹉螺号展开海底航行，旅程串起海洋奇观、科学想象和对自由的思考。适合喜欢冒险故事、海洋知识和早期科幻文学的读者。','科幻 海洋 冒险 科学想象 旅行 名著'),
 '嫌疑人X的献身':('一桩案件把数学教师与物理学家联系起来，调查过程围绕证据、逻辑推演和人物关系展开。小说既提供推理谜题，也讨论情感与牺牲，适合喜欢本格推理和缜密布局的读者。','悬疑 推理 犯罪 逻辑 数学 情感'),
 '哈利·波特与魔法石':('哈利进入霍格沃茨后结识伙伴、学习魔法并逐步发现校园秘密，成长经历与冒险主线交织。适合喜欢魔法世界、校园生活、友情合作和少年成长故事的读者，也适合关注奇幻冒险的读者。','奇幻 小说 魔法 校园 友情 少年成长'),
 '非暴力沟通':('本书围绕观察、感受、需要和请求介绍沟通方法，帮助读者区分事实判断与情绪表达，并练习提出清晰请求。适合关注亲密关系、团队沟通和冲突处理的读者。','心理 沟通 人际关系 情绪 需要 冲突处理'),
 '克拉拉与太阳':('人工智能伙伴克拉拉从观察者的视角理解家庭关系、孤独和成长，并尝试辨认人类情感与陪伴的意义。小说通过她与少女乔西的相处，讨论技术替代、身份差异和人与机器之间的信任，适合关注人工智能伦理与温和科幻叙事的读者。','人工智能 科幻 陪伴 孤独 成长 身份 伦理'),
 '仿生人会梦见电子羊吗？':('菲利普·迪克描写灾后地球上人类与仿生人的边界，并通过赏金猎人的追踪任务讨论同理心、身份和生命价值。作品把未来城市、科技控制和个人判断交织起来，适合关注人工智能伦理、仿生人以及人性问题的科幻读者。','仿生人 人工智能 科幻 身份 同理心 伦理'),
 '银河帝国：基地':('银河帝国衰落之际，心理史学家谢顿试图以数学模型预测社会变化，并安排基地保存知识、缩短文明倒退的时间。小说围绕计划、权力和群体选择展开，适合想读宏大宇宙设定、文明兴衰与科学推演的科幻读者。','科幻 银河 文明 历史预测 知识 社会'),
 '算法导论':('本书系统介绍算法设计与分析，涵盖排序、数据结构、图算法、动态规划、贪心策略和复杂度分析，并解释如何证明算法正确。适合计算机专业学生和程序开发者建立算法基础、练习问题建模与性能分析。','计算机 算法 数据结构 图论 动态规划 复杂度'),
 '动手学深度学习':('本书以可运行代码讲解神经网络、卷积网络、循环网络、注意力机制及计算机视觉和自然语言处理应用。读者可以边读边实现模型，观察训练过程并理解参数变化，适合希望通过实践学习深度学习的初学者。','人工智能 深度学习 代码 实践 神经网络 自然语言处理'),
 '人工智能：一种现代的方法':('本书从智能体和问题求解出发，系统介绍搜索、知识表示、逻辑推理、规划、机器学习和决策等人工智能基础内容。它侧重理论框架和方法比较，适合希望全面理解人工智能概念、算法类别及其应用边界的课程学习者。','人工智能 教材 搜索 推理 规划 智能体'),
 '统计学习方法':('本书围绕统计学习框架介绍感知机、朴素贝叶斯、决策树、支持向量机、提升方法、隐马尔可夫模型和条件随机场等算法。内容包含模型假设、推导和训练过程，适合具备概率基础、希望理解机器学习数学原理的读者。','统计学习 概率 数学 分类 模型 算法'),
 '乡土中国':('费孝通从乡村社会关系和生活结构出发，分析差序格局、礼治秩序、家族伦理及城乡联系等概念。文章帮助读者理解传统社会组织方式及其文化背景，适合社会学入门、乡村研究和中国社会文化课程阅读。','社会学 乡村 中国 文化 社会关系 礼治'),
 '思考，快与慢':('卡尼曼结合心理学实验讨论快速直觉和审慎推理两种思考方式，说明判断偏差、风险感知和决策习惯如何影响日常选择。读者可以据此观察自己如何评估证据与概率，适合关注认知心理、行为决策和理性判断的读者。','心理学 决策 判断偏差 思考 认知 风险'),
 '诡秘之主':('故事从蒸汽时代城市中的超凡事件展开，主人公克莱恩在调查线索、结识同伴和接触神秘力量的过程中逐步认识世界规则。作品融合悬疑、历史想象和奇幻冒险，适合喜欢层层揭谜、世界观探索和角色成长的读者。','奇幻 小说 蒸汽 神秘 悬疑 冒险 成长'),
 '追风筝的人':('小说通过阿米尔与哈桑从童年到成年的人生经历，描写友情、背叛、愧疚和弥补。故事连接阿富汗社会变化与个人选择，关注责任和救赎，适合希望阅读人物成长、跨文化背景和情感主题的读者。','外国文学 小说 友情 救赎 成长 阿富汗'),
 '傲慢与偏见':('小说围绕伊丽莎白与达西从误解到理解的关系变化，描写家庭处境、阶层观念和婚姻选择。作品以机智对话观察人物判断和社会礼俗，适合喜欢古典爱情小说、女性成长和社会讽刺的读者。','外国文学 小说 爱情 婚姻 阶层 女性成长'),
 '福尔摩斯探案集':('侦探福尔摩斯与华生通过现场观察、证词比较和逻辑推断调查不同案件，故事强调细节如何转化为证据。选集适合喜欢解谜、犯罪调查和搭档叙事的读者，也能帮助读者比较不同案件中的推理线索。','悬疑 推理 侦探 犯罪 证据 逻辑'),
 '东方快车谋杀案':('暴风雪让东方快车停在途中，车厢中的乘客与一桩命案形成封闭调查场景。波洛逐一核对证词和关系，揭开线索之间的矛盾，适合喜欢本格推理、群像嫌疑人和公平谜题的读者。','悬疑 推理 犯罪 侦探 证词 本格'),
 '无人生还':('一群互不熟悉的人受邀来到孤岛，随着危险接连发生，众人开始怀疑彼此并寻找生存办法。小说以有限场景和递进线索营造悬念，适合关注密室结构、心理变化和封闭环境推理的读者。','悬疑 推理 犯罪 孤岛 密室 心理'),
 '长安十二时辰':('故事把行动集中在唐代长安的一昼夜，张小敬与同伴在城市街巷中追查危机并争取时间。作品结合历史想象、城市空间和紧张推理，适合喜欢唐代背景、行动叙事和多线索悬疑的读者。','历史 小说 唐代 长安 悬疑 城市'),
 '琅琊榜':('梅长苏以新的身份回到朝堂，在复杂的皇族和官员关系中推进旧案调查与政治布局。故事围绕信任、选择和责任展开，结合历史架空、谋略和人物关系，适合喜欢权谋故事、群像和复仇线索的读者。','历史 小说 架空 谋略 朝堂 复仇'),
 '微微一笑很倾城':('贝微微与肖奈从校园相识并因网络游戏产生交集，故事交替呈现大学生活、团队合作和感情发展。作品基调轻松，适合喜欢校园爱情、网络游戏背景和青年成长题材的读者。','中国文学 小说 言情 爱情 校园 网络游戏'),
 '何以笙箫默':('赵默笙与何以琛在多年分别后重逢，过去的误会和当下的选择逐渐交织。小说围绕等待、信任和关系修复展开，适合喜欢都市爱情、人物重逢及情感成长故事的读者。','中国文学 小说 言情 爱情 都市 重逢')
}

def upgrade_search_catalog(lib):
    version='2026-12-search-content-v8'
    if lib.db.one('SELECT id FROM app_migrations WHERE id=?',(version,)):
        return
    admin=lib.db.one("SELECT id FROM users WHERE username='admin'")
    if not admin:
        return
    actor=lib.user(admin['id'])
    changed=0
    with lib.db.transaction():
        for title,(summary,extra_topics) in SEARCH_CONTENT.items():
            book=lib.db.one('SELECT id,topics FROM books WHERE title=? AND deleted=0',(title,))
            if not book:
                continue
            topics=' '.join(dict.fromkeys((book['topics']+' '+extra_topics).split()))
            lib.db.run('UPDATE books SET summary=?,topics=?,revision=revision+1 WHERE id=?',(summary,topics,book['id']))
            lib.queue(book['id'])
            changed+=1
        lib.audit(actor,'检索馆藏内容优化',version,{'updated_titles':changed})
        lib.db.run('INSERT INTO app_migrations(id,applied_at,details) VALUES(?,?,?)',(version,now(),json.dumps({'updated_titles':changed},ensure_ascii=False)))


def upgrade_catalog_scope(lib):
    version='2026-12-catalog-scope-v9'
    if lib.db.one('SELECT id FROM app_migrations WHERE id=?',(version,)):
        return
    from catalog_extra import ACTIVE_BOOK_TITLES,ACTIVE_MAGAZINE_TITLES,BOOK_CATEGORY_OVERRIDES,TITLES,MAGAZINES
    from seed import BOOKS
    known_titles={row[0] for row in TITLES}|{row[0] for row in MAGAZINES}|{row[1] for row in BOOKS}|{'馆员内部工作手册'}
    admin=lib.db.one("SELECT id FROM users WHERE username='admin'")
    if not admin:
        return
    actor=lib.user(admin['id'])
    rows=lib.db.rows('SELECT id,title,category_id,material_type,isbn FROM books WHERE deleted=0')
    active_ids={row['book_id'] for row in lib.db.rows("SELECT DISTINCT book_id FROM loans WHERE status='active'")}
    groups={}
    for book in rows:
        if book['title'] not in known_titles:continue
        if book['material_type']=='journal':
            keep=book['title'].split(' · ',1)[0] in ACTIVE_MAGAZINE_TITLES
        else:
            keep=book['title'] in ACTIVE_BOOK_TITLES
        if keep:groups.setdefault((book['material_type'],book['title']),[]).append(book)
    keep_ids=set(active_ids)
    for candidates in groups.values():
        candidates.sort(key=lambda b:(-int(b['id'] in active_ids),b['isbn'].startswith('CAT-'),b['isbn'],b['id']))
        keep_ids.add(candidates[0]['id'])
    grouped_ids={b['id'] for candidates in groups.values() for b in candidates}
    retired=0
    recategorized=0
    duplicates=0
    with lib.db.transaction():
        for book in rows:
            if book['title'] not in known_titles:continue
            if book['id'] in keep_ids:
                category=BOOK_CATEGORY_OVERRIDES.get(book['title'])
                if category:
                    category_id=lib.named('categories',category)
                    if category_id!=book['category_id']:
                        lib.db.run('UPDATE books SET category_id=?,revision=revision+1 WHERE id=?',(category_id,book['id']))
                        lib.queue(book['id'])
                        recategorized+=1
                continue
            if book['id'] in grouped_ids:duplicates+=1
            lib.db.run('UPDATE books SET deleted=1,revision=revision+1 WHERE id=?',(book['id'],))
            lib.db.run("UPDATE copies SET status='retired' WHERE book_id=? AND status<>'on_loan'",(book['id'],))
            lib.queue(book['id'])
            retired+=1
        details={'active_book_titles':len(ACTIVE_BOOK_TITLES),'active_magazine_titles':len(ACTIVE_MAGAZINE_TITLES),'retired_titles':retired,'duplicate_titles':duplicates,'recategorized_titles':recategorized}
        lib.audit(actor,'精简馆藏与分类',version,details)
        lib.db.run('INSERT INTO app_migrations(id,applied_at,details) VALUES(?,?,?)',(version,now(),json.dumps(details,ensure_ascii=False)))

