# SeekDB 智能图书馆

数据库课程综合实验。系统管理图书、期刊、馆藏副本和读者，支持借还、续借、逾期处理、统计与审计。读者可以用书名、ISBN、作者或自然语言找书，也可以从一本书查看相似馆藏。

## 架构和目录

浏览器访问 Python 标准库 HTTP 服务。服务端校验登录会话、角色及写请求，业务层通过事务更新 SeekDB Embedded 中的关系表。书目变化写入同步队列，后台用本地 BGE 模型生成 512 维向量并同步到 SeekDB HNSW。搜索结合公开性、库存和索引版本检查、查询条件、向量距离及 BM25 等词面证据进行筛选和排序。

| 位置 | 用途 |
| --- | --- |
| `web/`、`server.py`、`launch.py` | 页面、HTTP 接口、单线程数值计算环境配置及启动 |
| `runtime.py`、`database.py`、`service.py` | 初始化、数据库访问、业务规则和权限 |
| `seed.py`、`catalog_extra.py`、`migrations.py`、`sql/` | 初始馆藏、迁移、建表及查询示例 |
| `semantic.py`、`retrieval.py`、`query_logic.py`、`literal_match.py` | 向量同步与检索、评分、查询解析、直接匹配 |
| `verify.py`、`evaluation/` | 业务验收、检索测试、数据集和实验程序 |
| `evaluation/results/` | 冻结报告和原始 JSON，自动化测试直接读取 |

## 安装

推荐 x86-64 Linux 或 Windows 上的 WSL2 Ubuntu，使用 Python 3.12、Git 和 Bash。建议在 Linux 文件系统中克隆仓库。以下命令均在仓库根目录执行。Ubuntu 24.04 如缺少工具，可先安装 `git`、`python3.12-venv` 和 `python3-pip`。

### 1. 创建虚拟环境

以下版本与 S2.3b 记录一致。首次安装和下载模型需要网络。已有课程环境可直接激活并检查依赖。

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install 'torch==2.15.0+cpu' --index-url https://download.pytorch.org/whl/cpu
python -m pip install -r requirements.txt pylibseekdb==1.4.1.post3 transformers==5.24.1 numpy==2.5.5
python -m pip check
```

### 2. 下载并校验 BGE

默认模型目录如下。已有同版本模型时将 `LIBRARY_MODEL_PATH` 指向实际目录，跳过下载。模型仅从本地加载，目录内应直接包含 `model.safetensors` 和 `1_Pooling/`。

```bash
export LIBRARY_MODEL_PATH="$HOME/seekdb-labs/models/bge-small-zh-v1.5"
mkdir -p "$LIBRARY_MODEL_PATH"
hf download BAAI/bge-small-zh-v1.5 \
  config.json config_sentence_transformers.json modules.json model.safetensors \
  sentence_bert_config.json special_tokens_map.json tokenizer.json tokenizer_config.json \
  vocab.txt 1_Pooling/config.json \
  --revision 7999e1d3359715c523056ef9478215996d62a620 --local-dir "$LIBRARY_MODEL_PATH"
echo "354763b9b1357bc9c44f62c6be2276321081ed2567773608c0d0785b61d5a026  $LIBRARY_MODEL_PATH/model.safetensors" | sha256sum -c -
```

### 3. 启动服务

```bash
export LIBRARY_DATA_DIR="$HOME/seekdb-labs/library-system-data"
bash start.sh
```

在浏览器打开 [本地首页](http://localhost:8765)，按 Ctrl+C 停止服务。也可以在已激活的环境直接运行 `python launch.py`。端口冲突时用 `bash start.sh --port 8766`。服务绑定 `127.0.0.1`。

首次启动自动在数据目录的 `seekdb/` 中创建嵌入式 `smart_library`，执行建表、初始数据和迁移，再后台加载模型并同步索引。无需手工导入 SQL。管理员可在系统页面检查索引就绪状态和待同步记录。再次启动沿用原目录。`--data-dir` 优先于 `LIBRARY_DATA_DIR`。请勿让多个进程同时打开同一嵌入式库，实验和测试使用各自的临时库。

### 4. 启动方式与演示权限

- `bash start.sh` 和 `bash check_env.sh` 依次尝试项目的 `.venv`、`venv`、已激活环境、PATH 和原课程 lab0、lab3 环境。可用 `LIBRARY_PYTHON` 显式指定 Python 可执行文件。环境检查生成的 `env-diagnostics.json` 含机器路径，请勿上传。
- Windows 本地检出可双击 `启动系统.cmd` 或 `环境检查.cmd`。脚本在项目目录使用默认 WSL 发行版。可在 Windows 环境设置 `LIBRARY_WSL_DISTRO` 选择发行版，或用上述三个 `LIBRARY_*` 路径变量传入绝对 Linux 路径。WSL 终端中临时激活的环境不会自动传给双击启动的进程。
- 仅测试 SQL 业务可运行 `python launch.py --sql-test --data-dir "$(mktemp -d)"`。此模式使用 SQLite，搜索和相似图书接口不可用。

新建演示库的账号共用初始密码 `123456`。**仅限课程演示及本地测试，禁止用默认凭据对外部署。** 已修改密码的旧库请使用实际密码。

| 用户名 | 权限 |
| --- | --- |
| `admin` | 馆藏和读者管理、借还续借、统计、审计及索引管理 |
| `reader` | 检索公开馆藏、查看本人的借阅记录、修改本人密码 |
| `guest` | 只读查询公开馆藏，不能借阅和修改公共密码 |

## 验收和复测

在另一个终端激活同一环境并设置模型路径。前两项测试不加载 BGE。真实验收还会在 `~/seekdb-labs/` 新建 `library-acceptance-*` 数据目录，包含测试写入，请勿用作业务库。每次执行使用新的输出目录。

```bash
source .venv/bin/activate
export LIBRARY_MODEL_PATH="$HOME/seekdb-labs/models/bge-small-zh-v1.5"
mkdir -p "$HOME/seekdb-labs"
out=$(mktemp -d)
echo "$out"
python -m unittest discover -s evaluation -v
python verify.py --output "$out/basic.json"
python verify.py --live --output "$out/live.json"
```

在有 HEAD 的完整 Git 检出中，沿用上面的环境与 `out`，可分别运行 40 条开发查询和 S2.3b 四组对照。评测自动创建隔离库，输出只允许使用新文件名。

```bash
python -m evaluation.evaluate --output "$out/dev.json"
python -m evaluation.s23b --output "$out/s23b.json"
```

## 检索实验与已知限制

[评测说明与运行细节](evaluation/README.md) · [开发查询](evaluation/queries.json) · [初标 Qrels](evaluation/qrels.json) · [待审核项](evaluation/review_s23.json)

| 阶段 | 报告及主要内容 |
| --- | --- |
| S1 | [真实基线](evaluation/results/baseline.md)，建立指标和逐查询记录 |
| S2.0 | [消融实验](evaluation/results/ablation.md)，比较向量、前置过滤和截断 |
| S2.1 | [查询理解](evaluation/results/s21.md)，条件作用域、题材与分类 |
| S2.2 | [评分与选择](evaluation/results/s22.md)，分离基础相关性和排序奖励 |
| S2.3a | [词元与奖励](evaluation/results/s23a.md)，采用分界词元并取消弱重叠固定奖励 |
| S2.3b | [准入与英文边界](evaluation/results/s23b.md)，修复英文直接匹配，保留原字段豁免 |

冻结策略在旧 56 条上 Recall@10 为 97.96%。新增 44 条中，英文边界修复将缺藏误返从 9/11 降至 8/11。固定 0.45 门槛会损失 4 个已找回正例，因此没有采用。简介弱重叠仍可能放行无关候选，近义语义也不能保证技术实体一致。Q19 仍漏检，Q38 仍误返。三组样本都参与过开发或选型，标注待人工复核，不能据此估计最终独立测试成绩。

历史 JSON 是当时的结果证据。部分阶段在同一 HEAD 的不同工作区运行，阶段源码及临时对照文件没有全部归档。快照校验和当前复测可以执行，切换到记录的提交无法完整还原每个阶段。交付时修改了部分程序的输出保护，历史源码摘要保持实验当时的值。请保留仓库的 `.gitattributes`，勿格式化、转换换行或覆盖冻结 JSON。

## 常见问题

- **找不到 Python 或启动失败**　检查 `python --version`、`python -m pip check` 和 `LIBRARY_PYTHON`。Windows 可用 `wsl -l -v` 查看实际发行版。新检出建议用 `bash start.sh`，无需脚本可执行位。
- **搜索未就绪**　确认模型路径、权重校验和读取权限，等待后台同步完成，查看管理员系统状态与终端错误。检查是否使用了 `--sql-test`。
- **数据库打开失败**　检查数据目录写权限、剩余磁盘及占用该目录的其他进程。调试时指定独立新目录，保留原库。
- **哈希校验失败或输出已存在**　检查 Git 属性、原始字节和检出版本。对照历史结果时另选新输出路径，勿通过更新预期哈希跳过检查。
