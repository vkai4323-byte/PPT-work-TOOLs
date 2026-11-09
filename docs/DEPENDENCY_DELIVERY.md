# 依赖获取与版本记录

公开预览包只携带工具源码、安装器、固定版本清单和来源记录，不携带Python第三方wheel及源码归档。客户Codex运行安装器后，自动从https://pypi.org/simple获取依赖，不要求客户分别安装。

modules/creator-workflow/requirements-pypi-win-py313.lock固定25个运行依赖及原始发布文件SHA256；dependency-origins.json记录PyPI元数据返回的确切文件URL、版本、分发类型和许可标识。安装使用require-hashes，版本或文件不匹配即停止，不通过换浮动版本绕过。

除qrcode-terminal==0.8外均使用预编译wheel。该包官方版本只有源码分发，安装器先按build-requirements.lock固定安装setuptools与wheel，再用no-build-isolation自动构建；不在客户机使用浮动构建依赖。源码哈希与本地构建wheel哈希是不同概念，验收以官方源码哈希为输入依据。

包的原有许可证、版权及使用条件以其官方发行内容为准，安装到独立workflow-python环境，不重写许可证，也不将第三方代码改称Workbench自有代码。B站客户端官方来源为https://pypi.org/project/bilibili-api-python/17.4.2/及其链接的上游项目。

Python、OfficeCLI、WebBridge和Node由tools/bootstrap-lock.json固定来源与版本。Node只复用已验证的24.14.0完整发行版与官方可执行文件哈希；其他版本保留，工作台使用独立固定版。官方ZIP解压有独立worker超时；仅结束本次worker，残留stage保留。OfficeCLI安装核验改读固定文件哈希，不执行有技能刷新副作用的--version；实际编辑能力另做样本验证。

JS依赖由package-lock.json固定，浏览器由锁定的Playwright安装。浏览器安装记录browser-install-state.json：有界监督本次子进程树，以日志和文件变化判断进展；原缓存保留，新下载使用运行时内独立attempt目录。成功后实际启动并关闭一次自有headless Chromium，再登记真实路径。安装报告不等于页面取材或客户机验收通过。所有运行依赖需要安装时网络；失败由Codex读本地诊断接续，不要求客户处理命令。
