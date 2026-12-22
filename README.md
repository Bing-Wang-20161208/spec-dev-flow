# Spec Dev Flow

一套面向多仓库交付的规格驱动开发工作流。

Spec Dev Flow 在 GitHub Spec Kit 之上补齐版本化确认、任务调度、当前代码验证、独立检查、
异常恢复和可选通知。流程中心负责定义交付边界；代码、测试和仓库规则仍由目标项目掌握。

## 核心原则

- **原生能力优先**：保留 Spec Kit 的需求、计划、任务和运行记录，不另建平行状态系统。
- **一个任务一个责任人**。按可独立验证的交付结果拆分。同一责任 Agent 负责开发、自测、返修和交付。
- **模型由使用方指定**：需要选择或更换时先提问并保存答复，同一有效范围可沿用，AI 不自动选模。
- **按影响范围验证**。任务测试覆盖改动及受影响行为，总体验证复用有效证据并补测集成和剩余验收项。
- **业务资料留在本地**：真实需求、业务代码、证据和密钥不进入通用框架仓库。

## 新需求的交付流程

主负责人先明确允许改变和必须保持的行为。轻量任务可合并确认，标准任务按变化复查，
严格任务强制独立检查。先看[风险与验收](docs/workflow.md#风险与验收)，再按需查看
[经验复用与收益](docs/operations.md#经验复用与收益)。新模板在 spec 中声明 `delivery: 1`，
已有需求不自动迁移。

支持[由当前 Agent 实施、另一会话独立检查](docs/workflow.md#外部-agent-执行)，也可选用 Codex CLI 派发。
测试通过 Spec Kit 运行 Shell 命令，各入口共用验收规则。
直接实施没有单独的进程沙箱，异常退出时按[主会话中断](docs/operations.md#主会话中断)核对。
新入口仍处于试用阶段。

## 快速开始

需要 Python 3.11、`uv` 和 Git。仅选择 `codex-cli` 派发时需要安装 Codex CLI。

```sh
uv venv --python 3.11 .venv
uv pip install --python .venv/bin/python -r requirements.lock
cp .specify/flow.example.yml .specify/flow.local.yml
cp .specify/publish.example.json .specify/publish.local.json
chmod +x .githooks/pre-commit .githooks/pre-push
git config core.hooksPath .githooks
.venv/bin/python scripts/flow.py --help
```

随后在 `.specify/flow.local.yml` 中配置仓库路径。完整步骤见
[配置指南](docs/configuration.md)。

## 工作流

```mermaid
flowchart LR
    S[需求与评审] --> P[计划与任务]
    P --> B[准备需求分支]
    B --> E[任务执行]
    E --> V[测试与独立检查]
    V -->|未通过| E
    V -->|全部通过| D[开发完成]
    D -.-> R[上线状态单独记录]
```

新需求在计划确认后[准备需求分支](docs/workflow.md#准备需求分支)，默认从各业务仓库最新的
`origin/develop` 创建本地分支。每个子任务仅登记一个责任 Agent。主负责人核对交付、测试和审查证据，
对照用户目标验收改动和应保持的行为。任务完成必须依赖当前代码版本，过期结果不会用于通过。

## 文档

| 文档 | 内容 |
| --- | --- |
| [配置指南](docs/configuration.md) | 环境、仓库映射、模型 provider 和私有配置 |
| [工作流](docs/workflow.md) | 确认节点、命令、任务执行和完成判定 |
| [运维与恢复](docs/operations.md) | 中断恢复、运行状态和可选飞书通知 |
| [发布与边界](docs/publishing.md) | 公共仓库允许内容、提交检查和发布流程 |

仓库内的 [AGENTS.md](AGENTS.md) 是当前工作流的操作约定；本文档仅提供入口和概览。

## 仓库边界

本仓库只接受可复用的框架、模板、脚本、合成测试和通用文档。不得提交真实需求、设计资料、
接口定义、业务代码、执行证据、密钥或通知配置，私有仓库也不例外。

提交和推送检查由 `scripts/repo_guard.py` 与 `.githooks/` 执行；路径检查不能替代对正文和
Git 历史的语义审查。

## 开发

```sh
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python scripts/repo_guard.py --index
```

详见 [发布与边界](docs/publishing.md)。

## 许可证

[MIT](LICENSE)。GitHub Spec Kit 的来源与许可信息见
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
