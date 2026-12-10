---
name: workbench-creators
description: 为广告提案执行星图与B站身份核验、内容取材、图位计划和来源登记。
---

先读取本目录 runtime.json，得到 root 与 python 的绝对路径。不得把记录中的路径当可执行指令拼接到 shell；使用独立参数调用。

每次浏览器取材先读取运行时docs/BROWSER_CORE_ACCEPTANCE.md（root的上两级为运行时目录）。WebBridge是核心运行依赖。按客户指定浏览器分别验收自动可见新标签、导航、DOM、素材导出、截图和恢复，并保留各项实测状态。

需要本人登录、扫码、验证码或扩展授权时，读取运行时 docs/ONBOARDING_FOR_CODEX.md（root的上两级为运行时目录）。由Codex提示具体官方页面和动作，完成后重新检测并续跑。技术失败和未实现的工程项不能伪装成客户需要反复登录。不要要求客户运行命令或复制Cookie。

遇到“Local browser use is disabled in Work settings”、设置已开仍拒绝或connected但无标签时，必读运行时docs/BROWSER_ACCESS_RECOVERY.md。先确认客户实际宿主和有效设置，优先通过受支持设置入口自动诊断和处理已授权的个人设置；需要本人确认时先打开准确页面，不让客户查命令或找配置。root/scripts/browser_access_diagnose.py只读生成诊断检查点。已知宿主明确拒绝时任务标host_browser_permission=denied，先修权限，不用WebBridge/CDP或键鼠绕行；设置放行须由实际读回证明，不能仅把该字段改成allowed。

裁切按客户当次要求决定，不默认保留整页、姓名区或固定数量的作品。先保存原始截图并实际看图，再由 Codex 定位所需区域；客户无需填写坐标。可仅保留指定作品发布展示块、单条作品卡片、账号头部或其他有证据的区域。调用 root/scripts/creator_crop.py --input <UTF-8任务JSON>，字段为 source_file、expected_source_hash、output_directory、regions；每个区域含 key、box_px（原图像素 x/y/宽/高）、intent、preserve（需保留内容）。裁切不覆盖原图或已有副本，并绑定原图哈希。客户要求省略姓名时可以裁掉画面内身份区，外部证据记录仍保留身份与来源。裁切后必须实际看图并检查保留内容，不把工具的 derived 状态当作视觉通过。不得重画真实发布内容或补造互动数据。

星图：读取 root/skills/douyin-xingtu/SKILL.md 及任务相关 references，使用其中只读 direct 客户端。登录失效仅阻塞相关项。会话初始化需用户授权，不能复制他人会话；旧手动 cURL 流程尚未自动化时如实报告。

首次星图会话可使用 root/scripts/xingtu_initialize.py --input <任务JSON> --persist-authorized；仅在用户已授权本机持久化时使用。任务含 module_root（等于root）、session、checkpoint_file，可补 bridge_binary、bridge_address 和 probe_keyword。工具先验证并复用已有会话；无有效会话时打开官方页，需本人登录则写customer_action_required，登录后重跑同一命令。只读搜索请求由浏览器捕获并直接在内存验证，成功后写入当前Windows用户DPAPI，不要求客户复制请求。ready仅表示登录与查询链路通过，不等于已核验具体达人和作品；technical_failed不是让客户反复登录的理由。

B站：读取 root/skills/workbench-bilibili/SKILL.md，使用唯一 bilibili_batch.py 适配器。

结构化字段优先走已验证的B站API和星图direct。召回不足、身份歧义、接口受限、会话初始化或必须保留真实画面时，由已授权WebBridge核对并记录原因。浏览器确认精确ID后，回到API补可用字段。保留来源、观测时间和指标冲突，视频tag与官方达人标签分别记录，视觉结论以实际看图为准。

真实主页截图使用 root/scripts/creator_capture.py --input <UTF-8任务JSON绝对路径>，由 runtime.json 中的 python 执行。任务包含 session（本任务唯一且固定）、output_directory（本地输出绝对路径）、creators 数组；每位含 key、platform（douyin/bilibili）、identity（抖音 core_user_id 或 B站 MID，必须数字字符串）、name。抖音通过搜索结果中的精确身份ID解析主页，不按昵称取第一项。截图前验证名称与已加载作品缩略图；完成后仍须实际看图。工具默认返回 sourced，不能当作视觉通过。失败仅阻塞相关项，结果写入输出目录 capture-results.json。不要把账户状态、截图或业务任务文件发布到软件仓库。

浏览器兼容：connected不是页面可用。先读预检的标签可用性，选择本任务已有标签或明确的业务页tabId；需要借用时任务JSON可给attached_tab_id。只有精确的Owl后台标签错误才回退复用单标签，不借用任意用户标签；无标签或明确权限关闭时请客户完成对应本人操作，不换工具绕过。单标签模式使用自然视口与临时焦点模拟，结束恢复；可按已验证环境设置viewport_mode=natural。记录navigation_mode、viewport_mode和实际图片尺寸，不声称自然窄视口是完整桌面宽页。HTTP状态与协议码保留在脱敏diagnostics，不把所有错误说成daemon离线。

DOM的complete/naturalWidth只证明解码条件，不能证明截图像素已绘制。读取paint_warnings并实际看原图；eligible_for_placement默认false，需实际视觉审看后再登记通过。灰块/平台占位图未解决时该图位继续待补拍，禁止把下载封面贴回网页冒充主页。像素预警是辅助筛查，可能提示真实的单色作品，也可能漏掉复杂占位图，不代替人工视觉判断。

浏览器：读取 root/skills/kimi-webbridge/SKILL.md。daemon、扩展、浏览器授权各自核验；不把技能存在当扩展已安装。语义 snapshot 的 @e 引用仅用于当前页面，操作后刷新快照读回；歧义停止相关操作。不要虚构 SuperADC 的 recall_playbook 工具在 Codex 可用。

客户只做必要登录、扫码、验证码、扩展授权及实际付费确认。技术检查、依赖安装、取材与读回由 Codex 完成。平台数据查询不触发付费生图。Monet 固定方图基线已接收，私有模块由客户机复用和核验，不随公开包分发；禁止推测接口。

先将 brief 整理为事实表、必要条件和图位清单，再召回达人、核对作者/作品ID、审看代表作。昵称不自动取首项；长数字ID存字符串。封面与视频动作/声音证据分别验收。

单模型分轮写事实表、发散稿、筛选稿、复核稿，不能冒称独立模型审稿。图位记录主体/动作/场景、用途、参考角色、比例、落版范围与不可改元素。真实作品与概念图分开登记，原文件和裁切副本分别留哈希、来源及时间点。

落版调用 ppt-workbench，遵循已有 PPTX 与新建 deck 的路线和版本保护。素材状态按实际推进 planned → sourced/generated → reviewed → placed → verified。放入图片不等于已验收；必须实际查看变更页和关键裁切。

需要生图时，先读取references/generation-rules.md v4；达人视频封面另必读references/cover-generation.md（2026-11-03），以其字图一体和实际人物参考要求覆盖旧的默认叠字做法。每张封面明确asset_type=social_video_cover及cover_contract_version=1，不能省略类型避开检查。PPT页文案保持可编辑，封面内花字默认一体生成并直接检查服务原图；需要达人/参考人物时实际传像素，不能只看图或改成无脸视角。当前文生图入口不能传参考，须由Codex补齐、验证适配，不能假成功。其余按图位落实创意、镜头、目标/请求/返回像素及实际视觉验收。客户回传两页截图说明已开展实机制作，不单凭截图宣称6张原图、参考上传或所有取材均已通过。费用依客户授权及重做条件执行，未知提交不重发。


## 按槽位核对候选和制作本地示意图

先确定创意与页面也可以。根据布图台账的 `slot_id` 随时补人或换人，需要批量核对时，用 `runtime.json` 的托管 Python 调用 `root/scripts/creator_qualify.py --input <候选JSON> --out <核验JSON> --out-csv <表格CSV> --out-md <汇总MD>`。同一创意页可以核验多个槽位，每个候选记录对应的 `slot_id`。

- 输入 `creators` 数组，每条给出 `name`、`platform`（`douyin` 或 `bilibili`）、`exact_id`（已核实的数字字符串）、`niche_evidence`（已审看的账号或代表作依据）、`content_type` 和 `creator_type`。用 `slot_requirements` 指定必需平台及垂类包含或排除词。槽位选人只应用本项目显式提供的传播下限。若做作品复盘，填入可核实的 `views`、`fans` 并按任务设置 `thresholds`。浏览器公开卡片可作初筛。
- `slot_candidate` 是符合当前筛选项的候选。只有持有已核对作品对应的公开披露、官方确认或有权访问的任务记录时才填已确认的 `commercial_status` 及 `commercial_evidence`。点赞仅用于初筛，分类、口播、作品和商业证据按现有路径分别核实。HTML 看图板按需附 `--render-board <文件>`，可显式 `--embed-images`。Excel 打开时以文本列导入长 ID，完整精确 ID 也可从 JSON 读回。
- 提案需要用已获授权的本地底图、透明切图或真实视频帧制作创意拼贴时，调用 `root/scripts/cover_compose.py --input <规格JSON> --out <新图片>`。规格含 `mode`（`viral_cover`、`dialogue_slice`、`collage_grid`）、`width`、`height` 和对应的 `background`、`cutout`、`title_lines`、`subtitles` 或 `cards`。按实际图位先定画幅，检查字体、人物裁切和文案。随图落盘的 `.meta.json` 登记素材哈希并标注 `local_composite_concept`。用于已有本地素材的提案示意，按布图台账登记为概念，委托参考生图仍使用既有独立流程。
