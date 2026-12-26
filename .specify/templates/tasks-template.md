# Tasks: [FEATURE NAME]

**Input**: `spec.md` and `plan.md` in this feature directory

**Task size**: Use one task per independently verifiable outcome. Keep actual dependencies explicit. Small work may combine implementation and total verification.

**Verification**: Choose independent review per task risk. Strict tasks require it. Give each independently reusable check its own command and actual inputs. Reserve full regression across the requirement for final verification and explain any earlier broad checks in the plan.

## Phase 1: Implementation and Verification

- [ ] T001 [Replace with one independently verifiable outcome]
  - 仓库：app
  - 范围：["path/relative/to/repository"]
  - 依赖：[]
  - 类型：["研发", "总体验证"]
  - 风险：<轻量、标准或严格>
  - 风险依据：<说明影响范围、风险及是否需要独立检查>
  - 风险因素：[]
  - 允许改变：<本任务具体新增或改变的行为>
  - 必须保持：<相关原行为的触发条件和预期结果，或明确的隔离边界>
  - 依据：<需求条款和原有行为的代码、调用方或测试位置>
  - 任务上下文：<相关 UI 或契约位置、公共约定、必要的前置交付和调用方>
  - 验收标准：<变更和必须保持行为各自的验证步骤与预期结果>
  - 停止条件：<需用户补充决定或升级风险的具体情况>
  - 经验标签：[]
  - 独立检查：<是或否>
  - 验证命令：["<actual command from repository guidance>"]
  - 验证范围：{"<same command>":{"app":["<repository-relative implementation, test and relevant dependency paths>"]}}
  - 状态：待开发
  - 下一步：按已确认范围实施并运行验证
  - 阻塞：无
  - 证据：[]

## Dependencies & Execution Order

[List task dependencies and any required serial order. Keep status, next steps, blockers, and evidence under each task above.]
