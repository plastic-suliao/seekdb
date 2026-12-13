# S1 检索评测

[本次实验报告](results/baseline.md) · [逐条结果和馆藏快照](results/baseline.json) · [查询](queries.json) · [Agent 初标](qrels.json)

## 复现

当前代码运行的是 S2.3b 冻结策略。旧报告中的命令仅记录当时操作，历史源码和临时对照文件并未全部保存。交付阶段为 evaluate、s22、ablation 和 compare_s21 增加了输出保护，旧 JSON 中的源码哈希仍指向实验当时的版本。请勿重排 JSON 或转换其换行。

- python -m evaluation.compare_s21 从三份冻结结果重算比较项，默认另存 results/s21-rerun.json，保留历史源码哈希。
- python -m evaluation.ablation 默认输出 results/ablation-rerun.json，要求 A 组与 S1 一致，当前源码不满足时会中止。
- 复测当前代码见本页 S2.3b 一节。结果目录均相对于 evaluation/。

从 Git 仓库根目录在 WSL Ubuntu 或 Linux 执行。只跑指标单测和原有基础测试时仅需 Python 标准库。原有测试用自己的临时目录。

```bash
python3 -m unittest evaluation.test_metrics -v
python3 verify.py --output /tmp/library-basic.json
```

真实评测使用 Python 3.12 和本地 BAAI/bge-small-zh-v1.5。若已装好课程环境，激活对应 venv 并设置 `LIBRARY_MODEL_PATH` 即可。使用[根目录安装说明](../README.md)的项目环境可执行以下命令。若已有其他环境，保留自己的激活路径和模型路径。

```bash
source .venv/bin/activate
export LIBRARY_MODEL_PATH="$HOME/seekdb-labs/models/bge-small-zh-v1.5"
```

其他机器上可在新目录安装。模型下载需要网络，原检索引擎加载时只读本地文件。本次通过 hf-mirror.com 获取同一版本，核对了权重 SHA-256 和配置文件的 Git blob ID。可根据网络设置 `HF_ENDPOINT`。

```bash
mkdir -p "$HOME/seekdb-labs"
S1=$(mktemp -d "$HOME/seekdb-labs/s1.XXXXXXXX")
python3.12 -m venv "$S1/venv"
source "$S1/venv/bin/activate"
python -m pip install 'torch==2.15.0+cpu' --index-url https://download.pytorch.org/whl/cpu
python -m pip install -r requirements.txt pylibseekdb==1.4.1.post3 transformers==5.24.1 numpy==2.5.5
python -m pip check
export LIBRARY_MODEL_PATH="$S1/bge-small-zh-v1.5"
hf download BAAI/bge-small-zh-v1.5 --revision 7999e1d3359715c523056ef9478215996d62a620 \
  --include '*.json' --include '*.txt' --include 'model.safetensors' --include '1_Pooling/config.json' --local-dir "$LIBRARY_MODEL_PATH"
echo "354763b9b1357bc9c44f62c6be2276321081ed2567773608c0d0785b61d5a026  $LIBRARY_MODEL_PATH/model.safetensors" | sha256sum -c -
```

运行评测和可选的原项目真实集成验收。评测沿用启动脚本的线程限制，默认写入 `results/rerun.json`，保留 S1 快照。所有评测入口只创建新文件。重复执行时用 `--output` 指向新的路径。Markdown 是针对该次 JSON 的分析，复测不会改写它。

```bash
export OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
export VECLIB_MAXIMUM_THREADS=1 NUMEXPR_NUM_THREADS=1 TOKENIZERS_PARALLELISM=false
python -m evaluation.evaluate --output evaluation/results/rerun.json
python verify.py --live --output /tmp/library-live.json
```

每次创建全新 `library-s1-*` 临时目录，显式传给 `create_runtime`，忽略业务 `LIBRARY_DATA_DIR`。数据库为该目录内嵌的 smart_library，进程退出后目录交给系统临时目录策略处理。`verify.py --live` 另建 `~/seekdb-labs/library-acceptance-*`，会写入验收专用记录，不能拿它的库做基线。缺模型、索引异常、不可见 Gold、重复 ID、轮次排名不一致均中止，先检查进程退出码再读取输出。

## 从调用到排序

1. 网页 runSearch 发送 GET /api/search。`server.Application.dispatch` 校验去首尾空白后的 q 长 1–500，k 为 1–20，默认 20。评测登录固定 reader 并调用该方法，不传 k。仅测找书，不含相似图书、网络、登录、前端渲染。
2. `runtime.create_runtime` 用 `database.Database` 和 `seekdb_sql.open_sql` 连接内嵌 SeekDB，执行 schema.sql、upgrade_schema、seed.py、upgrade_data、upgrade_catalog_scope、upgrade_search_catalog。扩展条目来自 catalog_extra.py，最终简介和分类以迁移结果为准。sql/seed.sql 用于另行导入验收。
3. `Semantic.initialize` 加载 CPU 模型并创建 512 维 L2 HNSW 集合。`sync` 按 outbox 对书名、作者、分类、类型、主题、简介组合的 search_text 生成归一化 float32 向量，upsert 或删除、刷新并核对版本后清队列。启动时同步完成再对照全量 ID、文档、版本及过滤元数据，不启动后台线程。
4. `Semantic.search` 先由 `Library.catalog` 排除删除记录，非管理员只见公开记录，再按 category、available=1、material_type 过滤。`retrieval.interpret` 识别类别、否定、或、小说、期刊、名著、必需主题、子类型和扩展词。`accepts` 在业务候选上应用这些规则，无候选即返回空。
5. 对「为这个句子生成表示以用于检索相关文章：」加原查询做 BGE 归一化编码。SeekDB 按权限及适用的类别、类型条件查询，取 `min(count, max(80, 8*k))`。本库 58 条，直接调用 search 默认 5、显式 10、网页默认 20 的请求上限均为 58，只在末尾截断数不同。请求上限不保证召回全部。
6. 过滤非候选、版本不一致的记录。`Relevance` 按归一化二元字组计算 BM25（k1=1.2，b=0.75）与字段覆盖率，书名、作者、分类、主题、简介权重依次 0.32、0.30、0.10、0.16、0.12。单字、题名或编号和特定作者有额外硬规则。缺乏词面证据时按条件应用 0.35 和 0.48 余弦阈值。
7. 基础分为 `0.50*cos + 0.18*(1-exp(-BM25/12)) + 0.32*字段分`，cos 由 `1-distance²/2` 限幅得到。按代码优先级互斥加分 5、3.4、2.8、2、0.8、1.3 或 0.15。按分降序、题名升序，保留距首名不超过 0.20 的前 k 条。直接读取 `items` 顺序、id、isbn、title、distance、relevance_score 和 match_reasons。

## 标注与统计约定

- 先在独立 SQLite 中通过同一套初始化和迁移读取读者馆藏，仅用于标注。按题名、作者、主题、简介和结构化条件逐条判断，先固定文件再运行检索。以 schema 中唯一的 `books.isbn` 作为跨库业务键，包括 CAT、JNL 编号。`books.id` 为随机主键，见 JSON 的 `index.catalog` 及每条 items。每期独立计数。
- 改写对使用相同 base_intent_id、过滤条件和 Gold。歧义按 qrels.reason 的口径。初标待人工复核，修改应另存版本，重跑前对照文件 SHA-256、馆藏摘要和模型哈希。换馆藏后尤其需要重审空 Gold 和新增相关项。
- 按查询宏平均，空 Gold 排除全部相关性指标。Recall 为前 K 命中数除以 Gold 数，Precision 固定除以 K，Hit 表示至少一次命中。MRR 取前 10 首个命中名次倒数的均值，未命中计零。空结果率覆盖全部查询，误返回率只看空 Gold 中返回至少一条的比例。无分母记 null。
- 每条预热 1 次，固定顺序串行测 3 轮，perf_counter 包围 dispatch。均值、P50、P95 使用所有测量样本，分位在 (n−1)p 处线性插值。质量按首轮计一次。returned 为真实返回数，gold_ranks 缺失为 null。另用 sys.setprofile 在计时外回放一次，仅读取 accepts 和 Relevance.evaluate 的真实返回值。gold_trace 的 accepted=false 表示前置过滤，缺 distance 表示未见评分，score=null 表示评分函数拒绝。接口未单独给出 BM25 分项及全部向量候选。

## S2.2 评分与选择对照

上面的调用和截断说明记录 S1 历史行为。当前生产搜索先调用 `Relevance.assess` 提取证据与评分，再以 `select` 选择结果，详见 [S2.2 报告](results/s22.md) 和 [真实结果](results/s22.json)。[新增验证集](validation_s22.json) 包含 16 条独立查询和 Agent 初标，尚未人工复核。开发集沿用冻结的 40 条。

在仓库根目录使用前述 WSL 环境运行。安装到其他位置时替换前两行路径。

```bash
# 沿用上面激活的环境及 LIBRARY_MODEL_PATH
export OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
export VECLIB_MAXIMUM_THREADS=1 NUMEXPR_NUM_THREADS=1 TOKENIZERS_PARALLELISM=false
python -m unittest discover -s evaluation -v
python verify.py --output /tmp/s22-basic.json
python verify.py --live --output /tmp/s22-live.json
python -m evaluation.s22 --output /tmp/s22-rerun.json
```

`evaluation.s22` 使用 `evaluation.evaluate.run`、新建临时库、同一生产 `/api/search` 入口和 S1 计时流程。诊断回放从 `Semantic.search` 返回帧读取候选，不参与计时。先核对 S2.1 输入哈希、配置、模型与馆藏，再以同一候选重放旧拒绝规则和旧总分线。开发集回放的 40 条排序与分数须与 `results/s21.json` 完全一致。报告分别记录开发集和验证集，`legacy` 为旧选择策略回放，无独立计时。Markdown 是对本次冻结结果的人工整理，重跑输出 JSON。只需原 40 条时可运行 `python -m evaluation.evaluate --output /tmp/dev-rerun.json`。

首次实验在修改策略前另用原版和仅拆分版各自运行 40 条，临时 `control.json` 和 `refactor.json` 记录每条请求的 `observations[ISBN] = [distance, score 或 null]`。首次生成使用 `--controls` 传入这两个文件所在目录，额外核对逐候选等价性。两份中间文件和阶段性源码未随仓库分发。普通重跑省略该选项，仍可用 `equivalence.observation_sha256` 与已保存结果比对，并检查旧排名。历史 S2.0 消融程序要求 A 与 S1 完全一致，应在当时的生产源码上重现实验。不要将当前评测输出指向历史快照。

## S2.3a 真实四组实验与 S2.3b 诊断

[报告](results/s23a.md) · [实测数据](results/s23a.json) · [待审核项](review_s23.json)

使用上文的 Linux 或 WSL 环境，从仓库根目录执行。每次创建独立的临时数据库，四组共用同一索引。输出路径须为新文件，避免覆盖历史实验。

```bash
# 沿用上面激活的环境及 LIBRARY_MODEL_PATH
export OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
export VECLIB_MAXIMUM_THREADS=1 NUMEXPR_NUM_THREADS=1 TOKENIZERS_PARALLELISM=false
out=$(mktemp -d)
python -m unittest discover -s evaluation -v
python verify.py --output "$out/basic.json"
python verify.py --live --output "$out/live.json"
python -m evaluation.s23a --output "$out/s23a.json"
```

A 复现 S2.2，B 只替换词元，C 只去掉弱匹配奖励，D 使用当前生产评分。评测在独立单线程进程中短暂切换评分类。每组独立调用真实模型和索引，候选或距离不一致、A 无法复现旧分项时中止。两个数据集都参与了开发，沿用冻结标注。S2.2 历史回放使用旧评分适配器，原快照保持不变。

JSON 内按 `arms → A/B/C/D → development/validation` 读取。每组包含 `overall`、`by_category`、`queries` 和 `diagnostic`。按 query_id 和 ISBN 对照不同组。每条的 `tokens` 包括 BM25 词元、扩展前后核心词元、全馆 df、IDF 和未覆盖项。没有通过前置条件的候选时未创建评分器，tokens 为 null。`scores[ISBN]` 记录原始特征、逐字段命中、各词元 BM25 贡献、覆盖率、基础分、奖励和选择结果。`field_bypass` 是只取消字段豁免时触发的拒绝原因。`without_field_bypass` 仅用本轮候选进行诊断回放，没有独立延迟，也未改变生产拒绝逻辑。

## S2.3b 准入实验与人工审核交接

[报告](results/s23b.md) · [四组实测与六组回放](results/s23b.json) · [冻结的 44 条准入查询与 Agent 初标](validation_s23b.json)

从仓库根目录在配置好的 Linux 或 WSL 环境执行。脚本使用独立临时库和单线程进程，输出须为新文件。复核历史快照需保留 S2.3a 的 JSON。

```bash
# 沿用上面激活的环境及 LIBRARY_MODEL_PATH
export OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
export VECLIB_MAXIMUM_THREADS=1 NUMEXPR_NUM_THREADS=1 TOKENIZERS_PARALLELISM=false
out=$(mktemp -d)
python -m unittest discover -s evaluation -v
python verify.py --output "$out/basic.json"
python verify.py --live --output "$out/live.json"
python -m evaluation.s23b --output "$out/s23b.json"
for t in 0.40 0.45; do
  python -c "import sys,semantic,verify; from evaluation.s23b import trial_class; semantic.Relevance=verify.Relevance=trial_class($t); sys.exit(verify.main())" --output "$out/basic-$t.json"
  python -c "import sys,semantic,verify; from evaluation.s23b import trial_class; semantic.Relevance=verify.Relevance=trial_class($t); sys.exit(verify.main())" --live --output "$out/live-$t.json"
done
```

`live.before` 用旧的直接匹配方式复测冻结请求，`live.boundary` 为最终生产版。两者都保留原字段豁免。`live["0.40"]` 和 `live["0.45"]` 在边界修复基础上分别试验两个门槛，共用 boundary 的候选分数。每组提供请求、排名、耗时和 Gold 位置。只有英文字段匹配进入了生产修复。

`replay.before` 和 `replay.boundary` 各含六组准入结果。original 表示无限制豁免，disabled 表示只取消字段豁免。previous 合并 Q/V，admission 表示 T，另有 Q/V 分组。用 query_id 和 ISBN 对照 scores、tier、without_field、lost_gold、removed_non_gold 及各组排名。selected 为最终准入决策。新样本已用于选型，不能再充当最终独立测试。

首次运行的可选参数 `--controls` 指向修改前单独实测的 original.json 与 similar.json 所在临时目录。这两个额外中间文件未随仓库分发。常规复现省略该参数，仍会验证历史真实距离、当前各组候选及回放，另可将 checks.similar_sha256 与已保存的摘要比对。
