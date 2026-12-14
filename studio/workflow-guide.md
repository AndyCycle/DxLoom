# DxLoom 诊织 · 工作流手册

从仓库根目录运行 `python dxloom.py --open`，或双击根目录的 `start.cmd`。下文的进阶命令以 `studio/` 为工作目录。默认只监听 [127.0.0.1:8778](http://127.0.0.1:8778/)。Python 3.10+，默认模式无需安装依赖。多人共享部署需另设访问控制。用 Ctrl+C 停止服务。

## 1　图形界面

1. 选母方、通用或新生儿模板。母方模板包含妊娠字典，其余场景可自行提供词典。空白纯文本行会被忽略，每行一个诊断，默认按当前肯定断言处理。含不确定性或其他字段的输入建议用 JSONL。
2. 点击左侧模块添加节点。拖动或用上下箭头排序，点击 × 删除。流程按顺序执行，支持条件跳过与未命中回退。固定的输入检查始终先于远程调用。筛选只能放在模型前，模型需要上游目录，复核放末尾。
3. 选中节点后在右侧编辑参数。一个筛选可按诊断或其他字段包含、等于、排除指定文本。多个筛选连续执行。字典可设置优先匹配或多字典对照。目录默认只补缺少的一侧。模型建议单列，研究代理单列。
4. 每批至多 200 条、请求体上限 2 MB。运行中可以观察当前步骤，完成后点击任意节点查看该步的处理量、耗时、逐项结果与 JSON。人工复核节点标记待审，当前版本不写回病历。
5. 保存流程包含步骤、字段、所选模型与自备词典。输入、结果、凭据与远程授权不随流程保存。结果另行导出。导入流程时请确认词典没有个人信息。浏览器的临时运行记录在刷新后清空。

**单条示例**　将以下两行粘贴到母方模板的输入框。第一行有明确临产方式，第二行只记录剖宫产。

```jsonl
{"text":"早产","delivery":"剖宫产","onset":"自然临产"}
{"text":"早产","delivery":"剖宫产"}
```

前者可细分，后者保留临产方式待核。其他列用于风险排除时，context 填同一原行非风险列的独立短语数组，排除风险模板本身。conception 支持“自然受孕”和“助孕”。onset 可取“自然临产”“非自然临产”“引产”或留空。field 支持“产科合并症”“手术适应症”“孕期风险项”。

## 2　自备字典与标准目录

通用模板只查标准目录。自备字典为 JSON 数组，每条含 text 和至少一个编码。使用“导入流程”加载 [示例](examples/local.json)，输入“演示别称”。该示例仅示范匹配。语义、适用范围和数据权利由提供者核实。

```json
[{"text":"演示别称","cn":"E87.600","note":"仅用于导入演示"}]
```

cn 为医保临床码，mms 为 ICD-11 MMS 独立叶码。自备字典导入检查同词重复、目录存在性和母婴章节冲突。复杂组配需要在项目规则中维护。母方、通用和新生儿是主体过滤预设，其他专科使用通用预设及自备词典。新生儿预设不含独立专科规则。流程 JSON 不执行用户脚本。

公开版附 pregnancy.json 和 starter.json，包含妊娠医保候选、用于校验的医保子集以及部分官网展开关系。完整双码词典由使用者在本地维护。初次从 GitHub 启动如需 ICD-11，请在阅读 WHO 使用条款后按需执行下列命令，然后重启。无标准 MMS 目录时仅展示已有医保结果。第一条只加载 WHO，后两条用于同时更新医保章节。抓取使用官网页面中的公开章节和 PDF 校验值，失败时请保留旧版，遵守站点访问限制。

```bash
python prepare_catalog.py
python -m pip install requests
python nhsa_sync.py
python prepare_catalog.py --nhsa nhsa-stage
```

WHO 地址为 [2025-01 中文简表](https://icdcdn.who.int/static/releasefiles/2025-01/SimpleTabulation-ICD-11-MMS-zh.zip)。已下载可用 `--zip 文件名`。导入保留类别编码、中文标题与 URI。仅使用非扩展叶项，查阅正式定义请使用 WHO 浏览器。医保主条目取自 [ICD-10 医保 2.0](https://code.nhsa.gov.cn/search.html?sysflag=80) 的第 1–22 章，肿瘤形态学附录独立于本版诊断索引。官网“查看映射”额外码名标为 mapped_to，不能仅凭网页展开认定为当前结算可用。脚本保留已有映射子集，未自动抓取所有映射。2026-12-14 的核验信息在 source.json。

项目规则已有本地 rules.json 时优先使用它，否则读取 pregnancy.json。使用原结构复制并新增规则，保留旧 ID、版本和来源键，更新 version。修改前保留副本。可用 `python harness.py --rules next.json --search 词条` 预检，再用同盘原子替换。服务逐请求检查，遇错误继续使用内存中的有效版本，重启前需保证磁盘版本有效。规则中新的 ICD-11 表达式需要本机 WHO API 2025-01，默认 127.0.0.1:8382。未核实强制轴时保留待核。

## 3　调用内置模块

Python、CLI 和网页共用 Flow 和 Harness。调用方必须标明结构化输入的主体和断言。纯文本默认值仅适用于已分词确认的诊断。自定义过滤函数可用 Harness 的 stages 参数，函数返回原因文本时停止处理。

```python
from harness import Harness, case
from workflow import Flow

h = Harness()
plan = {"profile":"maternal","steps":[
    {"type":"maternal"}, {"type":"catalog"}, {"type":"review","when":"always"}
]}
job = Flow(plan, h)
for event in job.events([case("胎膜早破"), case("否认子痫")]):
    print(event["type"], event.get("hits"))
```

```bash
python workflow.py examples/obstetrics.json < examples/diagnoses.jsonl
python harness.py --search 胎膜早破
python -m unittest test_system test_flow
```

PowerShell 输入管道可用 `Get-Content -Encoding utf8 examples/diagnoses.jsonl | python workflow.py examples/obstetrics.json`。新模块可在 workflow.py 的 BLOCKS 注册显示名称和说明，Flow.stage 定义处理，Flow 构造函数校验依赖，并在 studio.html 添加参数编辑器。

| HTTP 接口 | 数据 |
|---|---|
| GET /health、/modules | 版本、加载错误、模块与模型 |
| POST /search | JSON 对象，text 为诊断或编码 |
| POST /code | 单条记录，profile、subject、time、assertion 和 text，母方还需要 field |
| POST /workflow | workflow 为流程配置，records 为数组，返回 input、start、step、result 的 NDJSON 流 |

```json
{"workflow":{"profile":"general","steps":[{"type":"catalog"},{"type":"review"}]},"records":["低钾血症"]}
```

结构化记录使用 subject=profile，time=current，assertion=affirmed。结果的 candidates 是条件候选，lookup 是目录检索，suggested 是模型排序，proxy 仅供研究。blocked 表示拦截，review 表示待核，conditional 表示条件候选。所有路径 writeback=false。

## 4　方舟与其他模型

设置环境变量 ARK_API_KEY 或 ARK_KEY_FILE。密钥文件可为一行密钥，或以 API Key Secret 为最后字段的文本。不要把密钥放在仓库中。启动命令示例：

```bash
python server.py --open --model doubao-seed-2-0-mini-260428
```

在模型节点选择已开通版本并勾选“允许本次调用方舟”。授权仅对一次运行有效。无授权、本机未配置密钥、没有检索候选或发现明显身份信息时，不调用模型。外发内容为当前检索词和候选标题。基础检查无法识别所有个人信息，使用前应完成脱敏。CLI 需要同时提供 --model 和 --allow-remote。Python 自备模型签名为 callable(text, choices)，choices 为 [编号, 体系, 中文标题] 的列表，返回从 1 开始的编号列表，每体系最多一个。超时、越界和不合格输出记录到 trace，保留本地结果。

International Classification of Diseases, Eleventh Revision (ICD-11), World Health Organization (WHO) 2019/2021. [ICD-11](https://icd.who.int/browse11) · [CC BY-ND 3.0 IGO](https://icd.who.int/icdapi/docs2/license/). 项目规则与测试为作者整理，不代表 WHO 或国家医保局。
