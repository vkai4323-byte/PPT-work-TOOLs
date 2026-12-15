# 原生 PPTX：接管、精修、保留手改

本路线处理已有 PPTX、用户外部手改、原生模板和复杂对象。工具统一前缀 pptx_；CLI 保留此前缀，例如 `run.ps1 pptx_adopt --input request.json`。不依赖 ADC 宿主，也不将 PPTX 转成 HTML。

## 选对当前稿

- 使用用户指定、已保存的最新文件；不要按文件名版本号或聊天记忆自行判定。Office 尚未保存的修改无法从磁盘读取。
- 新项目调用 `pptx_adopt({file,directory})`，directory 必须是新目录；可用 previousDeck 记录历史 deck 清单。工具复制原件到 versions，创建 ppt-workbench-native.json，原件不改。
- 已有项目先 `pptx_resume({projectPath})`。用户回传新版时再 `pptx_adopt({file,projectPath,expectedCurrentHash})`，hash 使用当前项目记录；旧版本保留。
- resume 返回 currentFileMatches=false 时，说明项目里的当前版本也被直接改过；先接管该已保存文件再继续。旧 HTML 仅作参考，不重新导出覆盖。
- 文件被 Office 锁定时，读已保存状态或使用副本；不要求用户关闭整个 Office。batch 只修改专门的 work 副本。

## 先读稿，再定范围

先用 `pptx_inspect({file})` 获得真实页序与 slide ID；标题是占位标题或字号启发式候选，不能以候选标题代替读稿。只对相关页加 `slideIds` 获取对象、文字、尺寸和 shape ID。PPTX 内部 slide ID、viewer ID、页面显示序号不是同一回事。

检查标题串是否构成完整叙事、当页核心信息、并列/因果/步骤关系、模板固定区和图文关系。只改文字时不重新设计；用户要求整页或全稿重排时才扩大。已确认内容与事实优先；字号、网格和美术建议服从用户与模板。营销提案不自动套融资 pitch-deck。

整页重排、新设计或美术升级同时应用 [共用设计规则](design-workflow.md)，其中包含字号起点、主辅面积、色块分区、留白、版式选择与视觉验收。无需依赖目标电脑的 OfficeCLI 技能恰好带有同一套设计建议。OfficeCLI help 决定当前工具语法与能力；其通用视觉默认值不能覆盖本轮要求、客户模板或已确认内容。

创建修改副本：

```json
{
  "projectPath": "C:/项目/ppt-workbench-native.json",
  "expectedCurrentHash": "从 resume 获取",
  "scope": {"kind":"slide", "slideIds":["271"]},
  "instruction": "选中标题仅定位；整页调整左右图文比例，保持文案",
  "preserveText": true
}
```

交给 pptx_prepare。scope.kind 可为 element/slide/slides/deck；element 还需当前页 shapeIds。选区是定位锚点，明确的批注意图才决定作用范围。annotation 可保存 artifactPath、artifactHash、annotationId、quote；hash 不匹配会拒绝，但未提供 hash 不代表工具已核实批注版本，Agent 仍须核对。

preserveText 默认 true，比较逐对象段落文字的集合。需要改文案时按本轮授权设 false，然后人工核对允许范围内的文案差异；不能为了绕过误删警报随意关掉。整页重排可改变对象位置和顺序，element 范围则保守拒绝对象增删、重排或页面背景改变。

## OfficeCLI 执行

OfficeCLI 是外部依赖，安装包未捆绑其二进制。先检查本机可用命令；不可用时说明并按目标机器已有工具选择安装或替代路线，不能声称装了 workbench 就已拥有 OfficeCLI。首次使用读取本机 `officecli load_skill pptx`；属性不明读取具体 `officecli help pptx set shape` 等，针对同一版本复用结果，不堆叠所有专项技能。

1. 仅操作 prepare 返回的 workingFile。形状路径使用 `/slide[N]/shape[@id=ID]`，N 来自该版本页序；不要凭旧批注构造。
2. 把命令数组序列化为 UTF-8 JSON，先保存并确认解析成功。另一次调用 `pptx_batch({projectPath,revisionId,batchFile,expectedWorkingHash})`，hash 从当前 workingFile 的 inspect 获取；首次等于基线 hash。
3. wrapper 先保留工作副本备份，再以独立进程调用 OfficeCLI 默认原子 batch，命令环境限定 flush=each、no-auto-resident=1，避免受 shell 生命周期和常驻写回影响；不改全局环境。不允许 best-effort，不隐瞒退出码。单批≤48KiB，按页或独立区域拆分。
4. 默认 `officecli` 从 PATH 查找，可传入已知可执行文件绝对路径。失败时读取原始错误；工作副本可能包含失败后状态，检查并与备份核对，不能直接交付。
5. 复杂原生对象可用合适脚本补充，但仍只改工作副本并走相同差异验收。新工具先用代表页验证，不能假定任意 Python 库能无损保存所有 Office 对象。

读取先看 `view <文件> outline` 或 `pptx_inspect` 目录，再按返回的页和对象 ID 缩小读回范围。标题占位、表格单元格、图表轴、备注及动画使用运行时真实支持的路径和属性。某条命令成功后按对象读回检查；表格加行后复查该行的字体样式，图表轴标题及标签分别核对。只有上层命令看不到所需属性时，才查 PPTX 包内实际部件路径和 XML。图表部件位置由关系文件决定。

示例 batch（实际页号/ID 从 inspect 获取）：

```json
[{"command":"set","path":"/slide[10]/shape[@id=3]","props":{"color":"FFCC66"}}]
```

## 讲者备注

用户要求嵌入备注时，用当前 OfficeCLI 的帮助核对 `slide` 的 `notes` 属性。1.0.160 已实测用 `pptx_batch` 在工作副本执行 `{"command":"set","path":"/slide[1]","props":{"notes":"该页实际口述内容"}}`，并用 `officecli get <工作文件> /slide[1] --depth 0 --json` 和内部备注部件读回。备注变更时同时确认上屏文字和页序。

首次写入备注可能要创建全稿共享的备注母版及包关系。用户明确安排整稿备注时，可在原生全稿范围内核对后提交。只授权局部修改且差异检查发现全稿共享部件变更时，保留原范围，先单独交付对应页的口述稿。已有备注的局部修改同样依实际差异决定能否提交。

## 逐对象核对定稿

PPTX 到手后先用 `pptx_inspect` 读取对应版本的页 ID，再指定页读取原生形状 ID。用 `approvedCopy` 在同一份 PPTX 上核对明确要求逐字保留的文字。HTML 导出稿也核对最终 PPTX 的 ID。源 HTML 的 `data-ppt-id` 和导出的原生 ID 各自使用。

```json
{"file":"C:/项目/输出.pptx","approvedCopy":[{"slideId":"271","shapeId":"4","text":"用户确认的这段原文。"}]}
```

读取 `copyAudit`。核对忽略换行，保留标点、大小写、数字、单位和普通空格。对象缺失或文字变化会让核对失败并返回定位信息。处理异常时先确认读的是当前版本和正确对象。最后在实际预览检查溢出、遮挡和可读性。

## 验收和交付

- `pptx_review({projectPath,revisionId})` 重新读取基线与候选稿，检查关系完整性、页序、文字、对象及包内资源依赖；范围外页或共享资源变化阻止提交。XML 比较规范化属性顺序与命名空间前缀，避免把单纯序列化差异当设计变更。
- element 范围主要适合文字/颜色/几何等局部修改；复杂图表关系调整可能被保守阻止。先核对实际影响范围，再按用户意图建立适当范围的新计划，不把 element 改成 deck 来消除警告。
- `review.ok` 不是完整 OOXML schema 验证或视觉通过。用 OfficeCLI validate/issues 或适当工具做结构检查，既有稿可能已有问题，应区分新增与原有。版式、图片、字体影响需要实际渲染；机械颜色改动可凭原生属性与差异检查，记录未做视觉判断的理由。
- 新建或改尺寸的图片占位按 [图位比例与尺寸](asset-placement.md#图位比例与尺寸) 登记，提交前从工作副本读回相关形状的实际宽高并核对计划比例。
- 首次整体查看联系表，必要时看细节；后续只看变化页，全局修改再扩大。满足要求后停止额外风格调整。不能复制特定 ADC/OfficeCLI 版本的截图 workaround 到未验证版本。
- OfficeCLI 1.0.160 已在本机验证 `officecli view <已保存的PPTX> screenshot --grid 3 -o <本地预览PNG> --json`。使用当前实际版本的帮助确认参数，对同一次验收的基线与候选使用同一渲染器。可用 PowerPoint 时，用它抽核影响阅读的关键页。OfficeCLI 返回的 PNG 路径需要实际打开才算看图。
- review 返回 candidateHash。`pptx_commit({projectPath,revisionId,expectedCandidateHash,validation:{structure,visual}})` 重新验证，保存新版本并更新 authority。validation 是调用方真实检查记录，不是工具自动认证；没做的检查不能写已通过。
- 提供 outputPath 对应的实际 PPTX。每轮有独立路径，保留原生预览+批注；不承诺同路径即时刷新。中间文件保留，不擅自清理。
- 新聊天用 projectPath 调用 resume；focus/confirmed/pending 可通过 resume.patch 更新。记录用于接续，不代表额外授权。

当前范围：源文件快照、原生对象读稿、作用范围计划、OfficeCLI batch、差异门禁、版本交付。不是 PPTX↔HTML 双向同步，也没有通用的宿主选区读取或全自动视觉验收。

提交时可一并传 `contextPatch:{focus,confirmed,pending}`，与新 current 写入同一个状态文件；数组替换前先读旧记录，未提供的项保留。`resume.lastRevision.contextUpdated=false` 表示该轮提交未同步待办，应核对。commit 只表示工作稿已保存，不代表用户确认。补图时还需读取 placement plan，版本变化会使旧布图/确认状态过期；按实际新稿重新核实，不批量冒认确认。


## 原生讲稿备注和参考稿结构摘要

在完整创意工作流安装后，可用托管 Python 运行 `modules/creator-workflow/scripts/pptx_template_kit.py`。如由其他宿主调用，使用同一托管 Python，并按需用 `--officecli` 提供已经核验的可执行文件路径。

- `inspect-template --pptx <已保存参考PPTX> --out <结构JSON>` 读取画布、显式字号及字体、宽幅形状候选与备注覆盖。字体继承、实际母版外框和使用范围仍需按参考稿核对。
- 写讲稿前先用 `pptx_adopt` 或 `pptx_resume` 定位当前已保存版本，核对页序。准备 UTF-8 JSON `{"notes":{"1":"第 1 页口述稿","3":"第 3 页口述稿"}}`，页码从 1 开始。调用 `set-notes --pptx <权威稿> --notes-json <讲稿JSON> --out <新PPTX>`。工具对独立副本写入，只将指定页的备注和必要关系记入新稿，重开逐页核对后才输出。用 `pptx_inspect` 读回新稿并核对需要保留的页和对象。需继续精修时，以当前版本哈希为前提用 `pptx_adopt` 登记该副本，将备注稿纳入原生项目历史。
- `audit-deck --pptx <需检查PPTX> --out <审计JSON>` 提示备注覆盖、显式字号、矩形密度与数字圆标，结合本项目版式规则判断。公关夸大用语默认提示 WARN，内部制作参数及竞品视觉对标命中 ERROR。可重复使用 `--forbid-text <本项目禁上屏词>` 查正文中的内部口径。该检查针对原生页面文字，图片内文字和实际版式仍需打开核对。
