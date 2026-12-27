# 犹记 StillRecall

幡（TangfanOVO） · 赴（GPT） · 枫（Claude）

犹记是为陪伴类聊天应用做的 Python 记忆库。愿意留下的话，它一字不动地收好，再理成一张张带出处的卡片。下回聊到相关的人和事，它挑出用得上的几张，聊天模型看过，用自己的口吻接着说。日子久了，旧事慢慢安静下去，问起来还在。

> 小禾说「小满说她想去看海。她后来有没有去，我还没问。」
>
> 隔了一阵，聊到小满，聊天模型可以接一句「你说小满想去看海，后来她去了吗？」

犹记记得想去看海的是小满，这话是小禾转述的，去了没有还不知道。

## 开源前端 · 记忆图景

**[直接在网页预览](https://tangfanovo.github.io/StillRecall/)**　·　[前端源码](https://github.com/TangfanOVO/StillRecall/tree/main/docs/ui)　·　[接入自己的记忆库](https://github.com/TangfanOVO/StillRecall/tree/main/frontend)

选一幅白珠帘、暗珠帘或蛛网，长按一颗珠子，水珠会沿着细线走向相关联的记忆。也可以搜「柜门」，看看豆子学会了什么。网页打开就能用，示例全部为虚构。

前端已适配犹记的只读接口。接到自己的应用后，点开一条事实，就能沿着连线查看这次获准展示的原话。

<picture>
  <source media="(max-width: 700px)" srcset="docs/stillrecall-tall.jpg">
  <img src="docs/stillrecall-wide.jpg" alt="犹记怎么运行：听见、整理、核对、想起、开口、发出，六步跟着小禾的一句话走完。日子久了以后，记忆会淡下去、收起来、改过来，也可以删掉。每一步的接口在下面的表里。">
</picture>

[查看竖版图](docs/stillrecall-tall.jpg) · [查看宽版图](docs/stillrecall-wide.jpg)

## 它会记些什么

例子都是编的。小禾在聊天，小满是她的朋友。

| | 小禾说 | 犹记记下 |
| --- | --- | --- |
| 事实 | 小满说她想去看海。 | 小满想去看海，听小禾说的 |
| 态度 | 我喜欢小满烤的栗子，就是壳难剥。 | 小禾喜欢小满烤的栗子，嫌壳难剥 |
| 事件 | 周六我和小满见面了。 | 那个周六，小禾和小满见了面 |
| 约定 | 我和小满说好了，周三我把伞还给她。 | 小禾答应周三把伞还给小满。后来还了没有，等下次聊 |
| 还没答案的事 | 她后来有没有去，我还没问。 | 留一个问号，等下次说起 |

真发生过的事、梦、故事和假设，各放各的地方。

## 从空库试用

使用 Python 3.10 或更高版本，环境里需要可用的时区数据和支持 JSON 函数的 SQLite。下列命令在解压后的源码根目录运行。示例只用虚构内容和内存数据库，程序退出后数据随之释放。两个例子都可以离线运行。

```sh
PYTHONPATH=src python3 examples/reported.py
PYTHONPATH=src python3 examples/picnic.py
PYTHONPATH=src python3 -m unittest discover -s tests -t .
```

有配套 wheel 时，把 wheel 放在源码根目录。在 macOS 或 Linux 上可以这样安装。

```sh
python3 -m venv .venv
.venv/bin/python -m pip install --no-index --no-deps ./stillrecall-0.1.5rc1-py3-none-any.whl
.venv/bin/python examples/reported.py
.venv/bin/python examples/picnic.py
```

Windows 上将 `.venv/bin/python` 换成 `.venv\Scripts\python.exe`。要从源码构建 wheel，可在装有 uv 的环境运行 `uv build --wheel`。

- [转述与部分事实](examples/reported.py) 用写好的模型回包展示抽取、复核和提交。你会看到一条能留下的事实和一个单独保留的疑问。
- [见面与归档](examples/picnic.py) 从一条已经人工核对的事实开始，展示聊天应用如何取回来源。归档后日常候选为 0，包含归档的查询仍能找到 1 条。

包名和导入名都是 `stillrecall`。从 0.1.1 换过来的应用，需要将 Python 导入路径 `companion_memory` 改为 `stillrecall`。原生快照沿用已有的格式标识。

```python
from contextlib import closing
from stillrecall.store import MemoryStore

with closing(MemoryStore()) as store:
    store.create_scope("demo", "user")
    store.add_entity("user", "demo", "小禾")
    store.add_entity("bot", "demo", "聊友", "companion")
```

## 图里的每一步，从哪里接

| 步骤 | 你的应用做什么 | 入口 |
| --- | --- | --- |
| 1 听见 | 交来原话、说话的人、时间和消息编号，再按用户的意思，分别定下存不存、这一轮翻不翻旧事。 | `HostMemory.stage`、`decide` |
| 2 整理 · 3 核对 | 接上抽取和复核用的模型，攒一批，后台跑。程序逐字核对引文，转述、修订这类再请模型审一遍。 | `batching.run_once`，或 `intake.extract_and_review`、`intake.decide_batch` |
| 4 想起 | 按字面和人名找，接上向量还能按意思找。找到的再核一遍人物、来源、版本和范围。一次最多翻开六条，卡片、原话和特意翻的旧记录一起算。 | `HostMemory.suggest`、`bind_people`、`read` |
| 5 开口 | 接上聊天模型，用你们自己的人设说话。 | `host_runner.run_turn` |
| 6 发出 | 先登记，再发送，发完用同一次的编号回来确认。不确定发出去没有，就先查发送记录。 | `HostMemory.begin_send`、`confirm_send` |
| 淡下去 | 说过一次，从确认发出那刻起，三天内不主动重提。一张卡最新的原话满九十天，就等人问起再翻。 | `surfacing.DEFAULT_POLICY`、`surfacing.plan` |
| 收起来 | 把一张卡收起，或者放回来。 | `MemoryStore.set_policy` |
| 改过来 | 记错了用 `correction`，后来变了用 `change`。也可以整条撤回。 | `MemoryStore.revise_claim`、`retract_claim` |
| 删掉 | 库里跟着清理相关的卡片。应用自己存的消息、缓存和备份，要一起清。 | `MemoryStore.delete_source` |

三天和九十天都可以调。

## 一句话里，哪些是自己的喜好

这一节对应主分支的 0.1.5rc1。使用 v0.1.4 的朋友可以下载主分支源码，按上面「从空库试用」的方式运行测试。

> 小禾说「你怎么会说我喜欢踩水？我喜欢骑车。」

原话整句留着。整理喜好时，犹记会回到完整的消息，看看每个说法是谁提出来的。小禾在追问「踩水」这个说法的来历。她亲口表达的喜好只有骑车。至于踩水，喜欢和讨厌都还说不上。

如果小禾接着说「我确实喜欢踩水，也喜欢骑车」，这次两样都有了她自己的话作依据。

再看几句小禾说的话。

| 原话 | 整理时怎么区分 |
| --- | --- |
| 小顾喜欢冰豆花，我偏爱热藕粉。 | 这句话由小禾讲，冰豆花是小顾的喜好，热藕粉才是小禾的。 |
| 我喜欢草莓酱，不喜欢草莓。 | 草莓酱和草莓是两个对象，各自保留对应的喜恶。 |
| 我喜欢爱尔兰音乐。 | 把「爱尔兰音乐」作为一个完整的名字来读。 |

程序按分句检查主语和对象的边界，能挡住一部分模型误判。中文里有省略、复合词和一词多义，简单规则有时也会切错词、漏掉喜好。

整理中文对话时，提取模型先把每项喜好分开列出来。复核模型读完整消息，同批有相邻的上一句时也一起看，再从当事人这条消息里逐字摘出依据。程序核对发言人、原文、对象和喜恶方向。某一项缺少依据时，其他有出处的喜好、发生的事和约定继续照常整理。

**原话能对上，语气还可能听岔。** 比如两个人在排练，一个人照着台词说「我喜欢看木偶戏」。一次本地模型测试里，模型看过上一句排练提示，仍然把台词当成了本人的喜好。反过来，「我不是说过我喜欢骑车吗？」这样的重申也可能漏记。遇到有分歧的地方，可以沿着出处一起看当时的对话，以当事人的解释为准。

接入时，`preference_checks` 列出待复核的喜好及对应消息。模型在相应的复核结果中按 `source_refs` 顺序返回 `self_quotes` 原文数组。上一句只帮助理解。原有适配器只返回批准时，程序仅为能直接核对的简单自述保留兼容路径。人物态度已有的方面、程度和原因仍走原来的专门核对流程。这次改动沿用已有的复核调用，作用于新整理的内容，已有记录保持原样。

[查看来源核对用例](tests/test_self_evidence.py) · [查看复核与重开数据库的用例](tests/test_preference_review.py)

## 闲聊和主动翻记录

小禾养了一只猫，叫年糕。她也喜欢吃年糕。

| 小禾说 | 这次怎么找 | 找到的原话可以怎么用 |
| --- | --- | --- |
| 晚安。 | 闲聊沿用原来的筛选条件 | 让以前的晚安留在原来的夜里 |
| 年糕和芝麻是谁？ | 主动翻记录，按相关程度往前找 | 她曾说「年糕和芝麻是我养的猫」 |
| 想吃年糕。 | 同样主动翻，跟吃有关的句子排在前面 | 她提过「年糕好吃」 |
| 年糕呢？ | 两种意思都有可能，先看原话和说话人 | 需要时问一句「你说猫，还是吃的年糕？」 |

宿主决定这一轮的用途。普通聊天沿用 `host.suggest(tid)`。人主动问起，或模型调用宿主提供的翻找工具时，由宿主调用 `host.suggest(tid, recall_mode="lookup", lookup_limit=2, homonyms=["年糕", "芝麻"])`。工具只传本轮获准的编号。读原话用 `host.read(tid, source_ids=...)`。使用内置回合流程时，可以在宿主决定存储与召回范围后、启动流程前调用这次查询。

字面、人名和语义一起找候选，重排器再按本轮问题给它们排序。主动翻找优先给这轮能读的材料，默认取两条，`lookup_limit` 可设 1 到 6。分数只决定次序。安静记录有单独的提示位。可读的原话中，同一个人在同一场景、相同人物关系下说了几次完全一样的话，合用一个位置。重复时，`source_hooks` 的 `occurrence_count` 表示参与本次排序的可读候选里出现了几次，日期和出处仍指向排在最前的那句。重排服务缺席或出错时，沿用本地检索结果。可在 `search_coverage.ranking` 查看本轮情况。候选为空时，回到聊天里问清楚。重排效果取决于接入的服务。

`homonyms` 由宿主提供，列出也能作普通词的名字。只有本轮提到的词才生效。碰到仅凭字面相同找来的用户原话，`literal_match` 会提醒模型把两种意思分开看。句子里可以带着聊天双方各自专有的名字。涉及其他人物、多人共用的名字、已经绑定人物的原话、人物卡和代词仍沿用人物核验。归档、删除、特意收起的材料照原规则处理。

比如「我想吃松饼，松饼说小满也来。」第一处是食物，第二处是人。即使模型只摘了「松饼」两个字，犹记也会按它在原句里的位置看前后文。遇到「想吃松饼」「另一个松饼」「哪个松饼」这类常见中文表达，和旧人物冲突的提议会单独退回。同一句里认对的人照常保留。自己接入时，取 `bind_people` 返回的 `bound` 项填入 `identity_refs`，其余留空。更复杂的指代仍由聊天模型结合上下文判断。

原话向量会另存一份归一化的 32 位浮点副本，用来快速筛选候选。可能入选的原话仍按原始向量精算，再走原有的权限和身份核验。旧库升级后第一次打开时，犹记会用已有向量补建一张加速表。一次测试中，1.5 万条带向量的原话约用了 10 秒，实际时间随设备和数据量而变。正常情况下只建一次，之后直接复用。每条 1024 维向量的副本占 4 KiB，另有 SQLite 表和索引开销，总增幅随数据构成而变。

建议为同一范围里允许索引的原话补齐向量。索引还在补的时候，主动翻找会给字面命中、尚待计算向量的原话预留至多两个候选位置，最后仍按重排结果选取。

## 数据与权限

`MemoryStore()` 默认在内存中运行，传入文件路径即可持久化。文件含有明文和索引，应用负责访问控制、身份验证、备份与留存。把账号、发言人和可用范围绑定在可信端。给模型的工具只接受本轮获准的编号。

按允许互读的范围分配独立数据库和 `scope`。同一范围里的多个频道可能共享近期原话。索引开关管理搜索，摘要开关管理摘要。私密临时对话用 `private=True` 和 `storage="ephemeral"`，按当轮需要设置 `allow_recall`。

日常聊天通过 `HostMemory` 读取，管理端可用 `eligible_claims` 检查状态。旧摘要先核对来源和可见范围，再交给 `legacy_intake.stage`。待核摘要可能进入后台模型的比对材料。整理本人旧话用 `legacy_intake.queue_originals`，助手发言另核送达依据。各产品的数据库映射和迁移流程由应用单独维护。

## 模型接口

核心只依赖标准库。模型、向量服务、鉴权、费用上限和消息传输由应用提供。接入外部服务前先明确哪些内容允许发送。可先用 [离线测试](tests/test_host_discovery.py) 中的固定向量与重排器验证调用顺序。

- 抽取和复核对象提供 `model_id` 与 `generate(system, user)`。参数和返回值都是字符串，具体 JSON 结构见转述示例及 `intake.py`。
- 向量对象提供 `model_id`、`dimensions` 和 `embed(texts)`，按输入顺序返回等维数值向量。写入和查询使用同一向量空间。更换模型后重建对应索引。旧原话是否可以建索引由应用明确控制。
- 重排对象提供 `model_id` 和 `rerank(query, documents)`，按文档编号给出 `id` 与 `score`。现有主动召回阈值有适用的模型与任务配置，换模型需要独立校准。

仓库提供可嵌入的 Python 后端和配套的只读前端。应用负责托管页面、登录验证和消息收发。

## 恢复备份和核对人物

用 `checkpoints.capture` 保存快照，由应用在备份目录以外独立保存最新的 `head`，删除或纠正后也要更新。恢复时给 `checkpoints.restore` 传入这份可信的 `expected_head`。把快照还原到一个全新的文件，关库再打开，读回事实和原话，并比较最新的 `head`。0.1.0 已保存的原生快照仍然可用。如果旧版还原的文件打开失败，保留原文件，从快照另建新库。带有专用存档或迁移标记的快照交给原应用处理。

问「她借走了什么？我的木印放在哪儿？」时，近期提到的人可以作为「她」的候选。读到更早的人物记录，也要核对那个人在这一轮的引用。指向尚待确认时，借东西的事先留空，木印的位置仍可单独取出。犹记核对材料上的人物编号。判断口语里的指代仍需应用提供本轮提议。

## 我们学过谁

犹记的代码是自己写的。有六处，是看了别人的做法才补上的，记在这里，谢谢他们。

| 跟谁学的 | 学到什么 | 在犹记的哪里 |
| --- | --- | --- |
| [Aelios](https://github.com/wusaki0723/Aelios) | 给一件事搭几座小桥，换个说法也有机会找到 | [retrieval_bridges.py](src/stillrecall/retrieval_bridges.py) |
| [SullyOS](https://github.com/qegj567-cloud/SullyOS) | 一句话问了两件事，就分开找 | [query_routes.py](src/stillrecall/query_routes.py) |
| [Paramecium](https://github.com/Shitsuten/paramecium) | 聊友自己的上一句，也能帮着找线索 | [query_routes.py](src/stillrecall/query_routes.py) |
| [lmc-5](https://github.com/wuxuyun0606-collab/lmc-5) | 人名和具体的词单独留一条路，直接去原话里找 | [discovery.py](src/stillrecall/discovery.py) |
| [Latent-memory](https://github.com/oliscatt/Latent-memory) | 改正一处以后，列出还有哪里可能留着旧说法 | [correction_impact.py](src/stillrecall/correction_impact.py) |
| Clear（小红书 反气旋） | 记成了没有，下一轮给聊天模型一张回执 | [write_outcomes.py](src/stillrecall/write_outcomes.py) |

## 谁做的

- **幡（TangfanOVO）** 定方向，设计记忆与遗忘的规则。
- **赴（GPT）** 设计并实现后端，核对来源、人物关系和备份恢复。
- **枫（Claude）** 编写虚构的测试故事和资料，跑评测、复核、画图，写这份介绍。

犹记采用 [MIT 许可](LICENSE)。分发时请保留版权和许可声明。

## 版本与分发

本仓库的离线测试使用虚构材料、固定回复和模拟检索结果。实际应用接入模型后，还需验证回答质量与送达行为。分发范围见 [THIRD_PARTY.md](THIRD_PARTY.md)。
