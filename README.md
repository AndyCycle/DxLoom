<p align="center"><img src="docs/mark.svg" width="100%" alt="DxLoom 诊织 · Diagnosis coding workflows"></p>

<p align="center">
  <a href="#启动工作台">快速开始</a>　·　
  <a href="studio/workflow-guide.md">工作流手册</a>　·　
  <a href="studio/评测报告.md">模型评测</a>　·　
  <a href="studio/examples">流程模板</a>
</p>

**DxLoom 诊织** 将自然语言诊断整理成可追溯的医保 ICD-10 与 WHO ICD-11 编码候选。在浏览器里编排处理步骤，查看每条诊断在哪一步命中、被拦截或需要复核。保存后的流程也能交给 Python 或 Agent 批量运行。

*Build a diagnosis coding workflow, inspect each decision, then run the same JSON plan from Python or the command line.*

> 适合科研数据整理、术语核对与人工审核。系统不做临床确诊，不自动填写病案或结算记录。公开包提供妊娠场景的医保规则和本地标准目录加载工具。完整项目双码对照、原始病历与 API 密钥未随仓库分发。

## 启动工作台

**Windows**　[下载 DxLoom](https://github.com/AndyCycle/DxLoom/archive/refs/heads/main.zip)，解压后双击根目录的 [start.cmd](start.cmd)。需要 Python 3.10 或更高版本，基础工作台使用标准库，无需方舟账号。

**命令行**　从仓库根目录启动工作台。

```bash
git clone https://github.com/AndyCycle/DxLoom.git
cd DxLoom
python dxloom.py --open
```

打开 [本机工作台](http://127.0.0.1:8778/)，点击 **运行流程**。选中“妊娠字典”查看中间结果。再试一次“早产”，分别填写剖宫产与是否自然临产，观察哪些条件改变了候选。

<p align="center"><img src="docs/workflow.png" width="100%" alt="DxLoom 公开版实测界面，左侧添加节点，中间调整顺序，右侧查看每一步的记录"></p>

| 你的任务 | 从这里开始 |
|---|---|
| 查术语、编码和适用条件 | [本机规则查询](http://127.0.0.1:8778/search) 支持中文、规则编号和编码反查 |
| 整理妊娠相关诊断 | 导入 [母方模板](studio/examples/obstetrics.json)，按背景字段核对语义与研究推断 |
| 处理其他专科 | 选通用模板，导入自己的 JSON 词典。[示例](studio/examples/local.json) 展示格式 |
| 不使用项目字典 | 移除字典节点，保留标准目录与可选的模型排序 |
| 自动化批处理 | 从界面保存流程，用 [CLI、Python 或 HTTP](studio/workflow-guide.md) 调用相同模块 |

## 按需加载标准目录

初次启动附 **273 条妊娠场景规则和 421 个医保检索条目**，其中包括暂缓和保留原文的规则。公开版默认不含完整标准目录。加载 WHO 简表后，工作流可在医保规则命中时继续查找缺少的 MMS 候选。请先阅读下方数据条款。

以下进阶操作均在 `studio` 目录中执行。导入完成后重启工作台。

```bash
cd studio

# 只加载 WHO 2025-01 中文简表
python prepare_catalog.py

# 同时核对国家医保局公开网页，重建本地目录
python -m pip install requests
python nhsa_sync.py
python prepare_catalog.py --nhsa nhsa-stage
```

2026-12-14 核验了 [医保查询网页](https://code.nhsa.gov.cn/search.html?sysflag=80) 的 22 章、形态学附录与页面 PDF 校验值。诊断索引包括 **33,304** 个章节主条目及 **106** 个展开映射条目。后者只覆盖部分“查看映射”结果，界面和 API 以来源关系区分。WHO 目录含 **16,019** 个非扩展叶码。目录快照不保证当前结算适用性。[核验记录](studio/source.json)

## 一个流程，两种使用方式

页面中添加、拖动或移除节点。可将字典设为仅未命中时执行，也可在两份字典间做对照。流程按顺序运行，支持条件跳过。每个步骤都能查看中间记录。导入的流程不会执行外部脚本。

```python
from harness import Harness, case
from workflow import Flow

plan = {"profile": "maternal", "steps": [
    {"type": "maternal"},
    {"type": "catalog", "when": "missing"},
    {"type": "review", "when": "always"}
]}
job = Flow(plan, Harness())
for event in job.events([case("胎膜早破"), case("否认子痫")]):
    if event["type"] == "step":
        print(event["kind"], event["ran"], event["blocked"])
```

**外部模型可选。** 使用环境变量 `ARK_API_KEY` 或 `ARK_KEY_FILE`，然后运行 `python server.py --open --model doubao-seed-2-0-mini-260428`。只有在界面授权本次调用后，模型才会收到检索词和候选标题。请仅使用已脱敏短语。模型只能选择候选编号，系统检查返回结构、范围和重复体系，失败时保留本地结果。详情见 [方舟与其他模型](studio/workflow-guide.md)。

## 加入字典能改善多少？

2026-12-14 使用方舟上四个实际开通的模型版本。下表均为**双码完全正确条数 / 32 个应编码样例**。另有 6 条应拦截样例由程序提前拦截。比较中的字典为本地完整双码版本。

| Seed 版本 | 直接生成 | 仅查标准目录 | 妊娠字典优先 | 字典优先准确率 | 字典优先覆盖率 |
|---|---:|---:|---:|---:|---:|
| 2.0 Mini · 260428 | 0 | 21 | 26 | 89.7% | 90.6% |
| 2.0 Lite · 260428 | 2 | 24 | 28 | 93.3% | 93.8% |
| 2.1 Pro · 260628 | 0 | 25 | 29 | 96.7% | 93.8% |
| 2.1 Pro · 260915 | 1 | 25 | 29 | 96.7% | 93.8% |

准确率按完整返回的双码计算，覆盖率按 32 个应编码词中返回双码的比例计算。16 个词命中既有规则，另 16 个自然语言改写由模型在目录中选择。字典优先复用同一模型的未命中排序结果，以隔离规则贡献。参考答案与规则共享项目口径。样本量较小，本表不能推算真实医院准确率。

[评测方法及错误分析](studio/评测报告.md)　·　[分项指标](studio/comparison_v14.json)　·　[合成输入](studio/samples.txt)　·　[评测脚本](studio/compare.py)

## 开发与验证

| 模块 | 用途 |
|---|---|
| [workflow.py](studio/workflow.py) | 编排、执行条件、节点事件、用户词典 |
| [harness.py](studio/harness.py) | 术语检索、码名核对、模型输出检查 |
| [engine.py](studio/engine.py) | 母方记录的字段条件与研究推断 |
| [server.py](studio/server.py) | 本机服务、流式接口和字典热更新 |
| [ark.py](studio/ark.py) | 火山方舟适配器 |

在 `studio` 运行 `python -m unittest test_system test_flow`。测试使用本地合成词，不需要外部模型。

项目早期通过清洗、检索、人工校正和统计复查探索产科编码流程。[前期探索 Demo](demo/README.md) 保留了这段方法演变，工作台可独立运行。

## 数据与使用边界

医保数据来自[国家医保信息业务编码标准数据库动态维护](https://code.nhsa.gov.cn/search.html?sysflag=80)。项目规则、附加标签与评测由作者整理，不代表国家医保局或 WHO。自行提供的词典需确认来源和使用权限。

International Classification of Diseases, Eleventh Revision (ICD-11), World Health Organization (WHO) 2019/2021. [ICD-11 Browser](https://icd.who.int/browse11) · [CC BY-ND 3.0 IGO](https://icd.who.int/icdapi/docs2/license/). WHO 对跨分类映射另有授权要求，详见[使用条款 §1.2.3](https://cdn.who.int/media/docs/default-source/classification/icd/icd11/icd11-license.pdf)。
