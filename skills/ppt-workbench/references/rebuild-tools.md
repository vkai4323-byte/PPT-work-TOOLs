# 外部重构与透明素材工具

适用于把参考图片重建为可编辑 PPTX、统一一组重构页面，或从复杂背景分离需要独立放置的主体。Workbench 原有 HTML 和原生 PPTX 入口按 [重建路线](rebuild-routing.md) 选择。

已查看 `kiakun-skills` 提交 `14ad2df91564f10bf08b82cffb7d6e9f5ecdbba9` 中的 `skills/ppt-rebuild-workflow`。该目录的增强代码可追溯到提交 `840fc43d5b9478fcb07e1087b3513f708dfc00e3`。 [版本固定的技能目录](https://github.com/kiakun-collab/kiakun-skills/tree/14ad2df91564f10bf08b82cffb7d6e9f5ecdbba9/skills/ppt-rebuild-workflow)

| 功能 | 入口与依赖 |
| --- | --- |
| 公共模板与数据解析 | `assets/runtime/layout-data.mjs` 可独立解析布局模板、逐页差异、表格或图表的数据绑定。解析结果可供后续构建使用。 |
| 从结构生成 PPTX | `assets/runtime/build-from-layout.mjs` 与 `rebuild-runtime.mjs` 使用 Presentations 的 `@oai/artifact-tool`、finalizer 和实际渲染环境。仅安装 Windows Workbench、Node 或选择 Claude Opus 不会带来这些依赖。 |
| 透明度核对 | `scripts/audit_image_alpha.py` 使用 Python 与 Pillow，读取资产清单后返回透明像素检查结果。检查结果需要结合目标主体和边缘看图。 |
| 辅助抠图 | `scripts/extract_asset_grabcut.py` 使用 Python、Pillow、NumPy 和 OpenCV。用源图像素标注粗略主体和背景区域，输出独立素材、遮罩、预览及坐标映射。可在独立任务环境运行。 |

需要复用外部工具时按其 `SKILL.md` 和具体任务参考准备参数。辅助抠图使用新输出目录，保留源图与输出指纹。放回时用 `outputToSource` 还原整个 PNG 外框在源图的位置，并用 `visibleBBoxSource` 检查实际主体，不把透明留白算进主体尺寸。 [辅助抠图参数](https://github.com/kiakun-collab/kiakun-skills/blob/14ad2df91564f10bf08b82cffb7d6e9f5ecdbba9/skills/ppt-rebuild-workflow/references/assisted-cutout.md)

本安装包提供逐对象定稿核对和对应工作规则。上述外部脚本从固定的上游目录按需调用。
