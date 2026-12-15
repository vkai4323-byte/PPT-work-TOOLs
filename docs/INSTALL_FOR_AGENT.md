# 在自有 Agent 中接入 PPT Workbench

Workbench 通过本地 MCP 或 CLI 处理 HTML deck 和 PPTX 文件。Claude Opus 由 Agent 的模型配置选择。Windows 安装器的自动注册面向 Codex，其他 Agent 通过自身支持的接口登记 Workbench。

## 安装和登记

1. 在 Agent 能运行本地进程和读写项目文件的 Windows 机器上，用已取得的 Workbench 安装包运行 `powershell -NoProfile -ExecutionPolicy Bypass -File .\install.ps1 -RuntimeOnly`。如果同一台机器已有 Codex 版，可直接复用实际安装路径，或用 `-InstallRoot` 创建独立运行时做试用。
2. 读取运行时目录中 `install-request.json` 的 `node`、`runtimeRoot`、`browsers`，用实际绝对路径配置 Agent 的 MCP 客户端。Claude Code 可在项目级 `.mcp.json` 登记，Claude Agent SDK 把同一条记录传给 TypeScript 的 `mcpServers` 或 Python 的 `mcp_servers`，由宿主完成工具许可。
3. 将整个 `skills/ppt-workbench` 目录作为宿主可读取的技能，保留相对路径的 references。宿主没有技能机制时，在 Agent 指令中指定从该目录读取工作流。新稿走 `deck_*`，已有或手改 PPTX 以最新已保存文件走 `pptx_*`。

`.mcp.json` 例子，三处路径用 `install-request.json` 的实际值替换。

```json
{
  "mcpServers": {
    "ppt_workbench": {
      "type": "stdio",
      "command": "C:/Program Files/nodejs/node.exe",
      "args": ["C:/PPTWorkbench/0.4.0-dev/src/mcp.mjs"],
      "env": {"PLAYWRIGHT_BROWSERS_PATH": "C:/PPTWorkbench/browsers"},
      "timeout": 180000
    }
  }
}
```

通用 MCP 客户端使用 `command`、`args` 和 `env`。`timeout` 示例是 Claude Code 配置项，其他宿主按本机策略设置超时。仅支持本地命令的 Agent 可用相同的 Node 和浏览器缓存运行 `src/cli.mjs <命令> --input <UTF-8 JSON>`。例如 `deck_check` 的 CLI 命令为 `check`，`pptx_inspect` 在 CLI 保留原名。

如果 Agent 只调用 Claude Messages API，随 API 使用的 MCP Connector 无法直接连接 Windows 上的 stdio 进程。由客户自己的工具执行端在可访问项目文件的机器上运行 Workbench，或者单独实现部署所需的远程工具接入。Workbench 当前只提供本地 stdio 和 CLI。[Claude Code MCP](https://code.claude.com/docs/en/mcp) · [Claude Agent SDK MCP](https://code.claude.com/docs/en/agent-sdk/mcp) · [Claude Messages API MCP Connector](https://platform.claude.com/docs/en/agents-and-tools/mcp-connector)

## 代表任务验收

在客户 Agent 中用选定的 Opus 先跑 `deck_doctor`，新建一页带标准图片占位和文字的 deck，运行 `deck_check` 和 `deck_export`，核对输出的 PPTX 文件能在目标机器打开。再用 `pptx_adopt` 和 `pptx_inspect` 打开该稿的副本，核对 Agent 能读取页和对象。若 Agent 运行在另一台机器，同时检查交付文件如何回到客户。

`-RuntimeOnly` 安装 PPT 核心。OfficeCLI 写稿、达人取材、WebBridge、Monet 和预览/批注界面各有自己的目标机依赖，按宿主和工作范围验收。Workbench 输出本地路径，视觉复查需要 Agent 的读图工具能访问该文件。

本地已用独立 MCP 客户端验证发现工具、保存图位、检查并导出。客户自有宿主与 Opus 的实际联调须在客户环境中完成。


## 已安装后的本地提案工具

完整创意工作流装好后，支持直接用 `workflow-python/Scripts/python.exe` 调用 `modules/creator-workflow/scripts` 下的槽位核对、封面合成和原生备注工具。Agent 按当前任务读取 [达人技能](../skills/workbench-creators/SKILL.md) 和 [原生编辑指引](../skills/ppt-workbench/references/native-pptx-workflow.md)，以独立参数调用，保留输出文件和版本记录。三个命令本身处理本地输入。首次安装仍需按锁文件获取依赖，在线取材和供应商生成仍依赖对应授权。客户自研宿主的调用与内网安装由代表机验证。

## 创意副手

仅做创意策划时，从运行时根目录读取 [modules/creative-toolkit/ENTRY.md](../modules/creative-toolkit/ENTRY.md)，按材料选入口。三项 CLI 使用 Python 标准库，可直接用托管 Python，路径参数按独立参数传入。内网无法检索时记录来源与缺口，先做有依据的部分。离线启动器只生成指令，实际权限、取材与执行结果由宿主确认。
