# 配置指南

## 环境

需要 Python 3.11、[uv](https://docs.astral.sh/uv/)、Git。选择 Codex CLI 派发时还需安装并登录该工具。项目锁定
Spec Kit 1.3.3，实际版本由 `requirements.lock` 决定。

```sh
uv venv --python 3.11 .venv
uv pip install --python .venv/bin/python -r requirements.lock
cp .specify/flow.example.yml .specify/flow.local.yml
cp .specify/publish.example.json .specify/publish.local.json
chmod +x .githooks/pre-commit .githooks/pre-push
git config core.hooksPath .githooks
```

需要消息通知时，再运行：

```sh
.venv/bin/python scripts/notify.py init
```

## 私有文件

| 文件 | 用途 |
| --- | --- |
| `.specify/flow.local.yml` | Codex provider、代码仓库路径和基线分支例外 |
| `.specify/publish.local.json` | 发布时拦截的本机关键词 |
| `.specify/notifications.local.json` | 可选飞书机器人配置 |

这些文件不进入版本控制。凭据、Webhook 和签名密钥不得放入命令参数、模型提示、日志或证据。

## 仓库映射

编辑 `.specify/flow.local.yml`：

```yaml
provider: null
repositories:
  app: /absolute/path/to/your-project
  admin: /absolute/path/to/your-admin-project
```

`repositories` 的键是任务使用的别名，值是独立 Git 仓库的绝对路径。一个流程中心可以绑定多个
仓库，但每个任务的仓库和文件范围仍须明确。

[准备需求分支](workflow.md#准备需求分支)默认使用最新的 `origin/develop`。只有使用方已确认
其他基线时，才在同一配置文件顶层按仓库别名填写例外。分支名省略 `origin/` 前缀。

```yaml
branch_bases:
  app: main
```

此例中 `app` 使用 `origin/main`，`admin` 仍使用 `origin/develop`。远端缺少指定分支时停止。

目标仓库的编码规范、依赖版本、启动方式和验证命令以该仓库就近的 `AGENTS.md` 与项目文档为准。

## 人工模型选择

模型由使用方在问答节点指定，规则适用于不同执行工具，不依赖特定网关或固定模型清单。
首次指定、变更模型/入口/推理档位或任务/计划版本变化时，先说明任务、实现或检查阶段、
实际执行入口以及已知可选项，再询问使用方并等待答复。可选项无法查询时如实说明，不伪造列表。
只有实际收到答复后才能用 `select-model` 保存；AI 不代选、不自动升级、降级或失败后换模型。
同一任务/阶段、入口和计划版本的选择可以沿用，重试不用重复询问。操作见[工作流](workflow.md)。

人工选择保存在 `tasks.md` 对应任务的 `模型选择` 字段，按阶段记录入口、模型、推理档位、
用户原话、来源、时间和计划版本。保存选择不改变需求/计划确认版本。执行记录保留当次选择副本。
调用能力受实际工具约束；无法指定使用方要求的模型时说明限制，等待使用方决定，不静默替换。

### 现有 CLI 辅助入口

`flow.py run --phase test` 经 Spec Kit 执行 Shell 命令。外部 Agent 通过[直接执行](workflow.md#外部-agent-执行)实施和审查。
本机默认保持 `provider: null`，不覆盖该 CLI 的当前配置；只有明确需要覆盖时才填写
本机已配置的 provider 名称，不要保存模型 ID 或凭据。

需要展示该 CLI 可选项时可运行（其他入口不强制执行此命令）：

```sh
.venv/bin/python scripts/flow.py models
```

命令通过 `codex debug models` 读取该 CLI 当前配置提供的目录，仅辅助回答，不负责选择。
`flow.py run` 派发实现或审查时首先要求对应阶段有当前计划版本的 `codex-cli` 人工选择；可省略 `--model`
和 `--effort` 以使用已保存值，显式传参必须与用户选择一致。随后校验目录和推理档位；
读取或校验失败时停止派发，不回退到旧清单或预设型号。目录可见不保证本次调用成功，
实际可调用性仍结合执行结果和 `model-report` 观测核对。后续无法确认实际下游模型或用量时，
应将相关字段记录为“未知”。

### 执行入口与模型范围

框架中的任务责任与具体执行入口分别记录。选择模型时，先核对本次实际使用的入口及其
支持能力。

| 执行入口 | 模型范围与调用方式 |
| --- | --- |
| `run --phase implement/review` | 经 Spec Kit 调用 `codex exec`。核对人工选择后校验当前 CLI 目录，并传入已确认模型及推理档位。 |
| 直接执行 | `direct-start --channel <入口> --phase <阶段>` 由当前工具实施或独立检查，默认值为 `main-session` 和 `implement`。`direct-start` 核对声明的模型与档位和使用方答复一致，不能自动验证或切换桌面会话模型。实际身份不可核实时记录未知。 |
| 当前会话的内置子 Agent 工具 | 使用方指定该工具支持的模型；仅能继承时需先说明限制并取得决定。 |
| 独立会话或其他执行工具 | 由使用方指定入口和模型，按工具实际能力执行并记录证据。创建会话遵循工具的用户授权要求。 |

各入口分别核对当前暴露的模型选项；CLI 目录仅用于 CLI 通道选型。框架不要求安装特定
模型网关，也不自行维护 provider 专用的模型 JSON；可选项来源由实际执行入口决定。

目录可见性、请求参数已传入、调用成功和实际下游模型身份分别核对。执行记录保存实际使用
的通道及请求模型，实际下游模型无法核实时标记为“未知”。测试阶段运行已确认的 shell
命令，模型选择用于实现和独立检查阶段。

## 发布拦截

编辑 `.specify/publish.local.json`：

```json
{
  "blocked_terms": []
}
```

可加入组织名称、仓库标识和其他不应出现在公共框架文件中的词。该检查只辅助发现风险，最终
仍需人工或 AI 审查文件正文、提交说明和 Git 历史。

## 通知配置

`notify.py init` 会生成本地配置。文件权限应为 `600`；不配置通知也可以使用完整开发流程。
通知的发送行为和命令见[运维与恢复](operations.md)。
