# 犹记开源前端 · 记忆图景

[直接在网页预览](https://tangfanovo.github.io/StillRecall/) · [页面入口](../docs/index.html) · [界面源码](../docs/ui) · [Python 适配器](stillrecall_ui.py)

长按可查看相关联的记忆。水珠沿着细线跑，右边会列出相连的记录。手机上，列表排在画面下方。点一条记录可以继续看，点「返回」回到上一条。白珠帘、暗珠帘和蛛网共用同一份数据。

网页预览里的示例全部为虚构。在搜索框里输入「柜门」，选一条和豆子有关的记忆，试试沿线找回它的来龙去脉。「你说一句」和「夜里」会用虚构片段演示召回与整理的过程。

## 在本机改界面

从仓库根目录启动静态预览，用浏览器打开 [本机页面](http://127.0.0.1:8000/)。

```sh
python3 -m http.server 8000 --bind 127.0.0.1 --directory docs
```

页面使用原生 JavaScript 和 Canvas，直接编辑 [`docs/ui/`](../docs/ui) 中的文件，刷新即可。

| 想改的内容 | 文件 |
| --- | --- |
| 页面布局、工具栏、说明 | `docs/index.html`、`main.js`、`scene.css`、`reader.css` |
| 记忆、人物与关联 | `memory.js`、`reader.js`，预览数据在 `sample.js` |
| 长按和水珠沿线传递 | `core.js` 中的 `Card`、`Spread` 和 `drawLinks` |
| 珠帘、蛛网和材质 | `s_curtain.js`、`white.js`、`s_web.js`、`atlas.js` 和 `materials/` |

## 在自己的应用里接入犹记

这是一个只读视图。应用在服务器上决定当前用户能看哪些内容，再把本轮 `HostMemory.read()` 的结果交给适配器。选择同一条事实和它的原话时，适配器用出处编号把两者连起来。只选事实时，页面单独展示这条事实。

1. 将 `frontend/` 和 `docs/` 按仓库结构放在应用里，保留相邻位置。应用负责身份验证和每次展示前的权限检查。
2. 从已有的记忆读取流程取得本轮结果。把**获准展示**的事实编号和原话编号分别传给 `render`。示例中的变量都由应用提供。完整的虚构数据流程见 [test_ui.py](test_ui.py)。
3. 例如用 `/memory/` 返回生成的 HTML，在 `/memory/ui/` 提供 `docs/ui/` 里的静态文件。为 HTML 设置 `Content-Type: text/html; charset=utf-8` 和 `Cache-Control: private, no-store`。真实记录留在自己的应用里，GitHub Pages 只放虚构预览。

```python
from frontend.stillrecall_ui import render

# 在本轮已允许召回、已经取得可读编号后调用。
receipt = host.read(tid, claim_ids=readable_claims, source_ids=readable_sources)
html = render(
    receipt,
    claim_ids=display_claims,
    source_ids=display_sources,
    names=display_names,  # 可选，人物编号到可见称呼
    core_ids=core_claims,  # 可选，应用标为核心的事实编号
)
```

界面按以下方式投影当前结果，原库里的层级和内容保持原样。

| 界面 | 展示内容 |
| --- | --- |
| 流水 | 允许展示的有效原话与说话人 |
| 事实 | 已发布的现实记录，按主体或态度持有人归到人物下 |
| 核心 | 应用通过 `core_ids` 指定且本轮可展示的事实 |
| 连线 | 事实的出处与本次可见原话编号相同 |
| 沉淀 | 只读适配器留空。网页预览里有虚构的归档、梦和旧版本 |

当前结果为部分可读时，只投影获准的条目。拒绝读取或没有选中任何内容时，页面显示空状态。搜索只查本次页面内容。应用切换用户、退出或撤回权限时，应随之关闭或刷新视图，重新获取授权范围内的内容。

## 本机核对

```sh
PYTHONPATH=src python3 frontend/test_ui.py
```

运行测试会在内存里建一个虚构的小库，核对出处连线、可见范围、拒绝读取和文本呈现。界面可单独按 [MIT 许可](../LICENSE) 随应用使用。
