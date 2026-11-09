# 单参考生图入口

2026-11-04吸收客户两轮回传的单参考代码。客户机游戏角色参考与图内中文标题样本成功；本机离线复验成功。客户原PPT、其余五张图和完整浏览器截图验收仍未完成，不宣称整套流程通过。

## Codex执行路径

需要参考像素的封面，保留普通run.py的文生图阻断，改用modules/generation/reference_run.py。它依赖已验证私有MonetTransport绑定及运行时Python/Pillow；私有绑定按本机实际文件和哈希重新登记，不迁移凭据。安装只交付代码与配置示例，不自动调用上传或生图。

1. 按generation-rules.md和cover-generation.md审看参考，确定主体是游戏角色还是本人。当前仅验证单参考游戏角色；真人肖像、多参考、透明、蒙版及并发不自动启用。
2. 复制modules/generation/reference-provider.example.json到客户任务目录，保留其实际文档来源。upload_path为客户实测POST /api/v1/files；base_url和鉴权复用客户私有适配，不从示例构造凭据。上传独立费用未知。文档来源是客户已读记录，非制作方本轮在线重读。
3. 建立独立reference_single_sample计划：job_id/slot_id/slide_id、generation_rules_version=4、title_render_mode=provider_pixels、title_text、identity_target、preflight_review=passed、provider_config_sha256；provider_params只含model/prompt/size/n/quality/output_format/background，限定gpt-image-2、medium、2048x1152、1、png、opaque。references只能一项，含file/sha256/role/source/actual_review/review_status=passed；role须creator_identity或character_identity，实际用途不得混淆。title_text须逐字存在于prompt。
4. 先运行check --plan <绝对路径> --provider-config <绝对路径>，不读凭据或联网。新上传/提交前根据实际客户授权建立精确plan哈希对应的approval；不复用首轮六图或之前样本授权。authorize_reference()校验authorized_plan_hashes、scope=reference_single_sample、billing_pool=personal、authorized_actions=[upload_references,submit_one_image]、authorization_id、customer_confirmation及fee_uncertainty_acknowledged。已有明确且覆盖本任务的授权按原范围执行，不逐步重复问。
5. 依次调用upload、submit、status、download；各带--plan、--provider-config、--runtime-root、--jobs-root与--execute-authorized，upload/submit另带--approval。使用运行时workflow-python/Scripts/python.exe。Codex执行命令，客户不用操作终端。
6. 上传发送真实文件字节；同源下载回核源哈希后物化params.images，禁止本地路径冒充云端参考。供应商原PNG保存后实际看图：参考采用、标题逐字、比例和裁切安全区。状态downloaded_not_reviewed不代表视觉通过，PPT落版仍按最新版接管及视觉检查规则执行。

## 恢复

退出码0表示本次操作正常，pending仍未完成；2为异常，3为明确失败/取消等终态，4为未知供应商状态。终态与已下载成功状态不回退pending；不自动重发。上传或付费提交结果不明时保持台账，不删除记录、不更换job_id绕过。完整上传关联可用verify只读回核；已成功旧任务用原计划/原配置查询下载。文件哈希或私有适配版本冲突应先保全、核对，不能覆盖客户成功修复。

原始客户报告与参考图属于本地证据，不随安装包公开分发。示例只公开接口结构和正式文档链接，不含Cookie、AK/SK、JWT、签名链接或账户配置。
