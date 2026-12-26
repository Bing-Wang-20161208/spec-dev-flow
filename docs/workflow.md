# 工作流

## 生命周期

1. 在 `specs/<feature>/spec.md` 记录需求来源、范围、UI、验收标准和用户决定。
2. 完成需求/UI 评审，并通过 `approve` 保存对应当前版本的确认。
3. 生成 `plan.md` 和 `tasks.md`，明确仓库、范围、依赖、API/mock 策略和验证命令。
4. 完成执行计划确认。
5. 为每个子任务登记一个责任 Agent，需要模型时通过问答取得使用方指定并保存。首次实施前准备需求分支。
6. 收集当前代码的测试、独立检查和总体验证证据。
7. 通过 `complete` 完成任务或父需求；上线状态单独维护。

真实接口是否可用及接口地址只接受用户明确提供的信息，不从代码或环境配置推断为已就绪。

## 需求与拆分

1. 仅对正式产品/业务需求建立 `specs/<feature>/`。开始前读取用户当前需求资料、相关代码和目标仓库规则；不要为系统维护、一般项目清单或 skill 配置创建业务需求。
2. 用原生 Spec Kit skills 完成需求澄清、spec、plan、tasks 和一致性分析。需求或验收有歧义时先询问用户；不得把推断写成用户决定。
3. 已经明确的信息按 spec 模板写入，不重复询问。评审前确认是否需要补 UI；需要时先取得设计容器链接；由 AI 从链接和 MCP 补齐 file/page/node，能自行取得的定位信息不重复要求用户填写。无 UI 也需记录用户确认。
4. plan YAML 必须记录 API/mock 状态、仓库 OpenAPI 路径及接口地址。接口定义来自目标仓库 OpenAPI；真实接口就绪与地址只接受用户明确提供，不根据代码、环境或推断标成可用。真实接口已就绪时不强制先做 mock。需要先 mock 时，将前端/mock 开发与后续真实联调/清理拆为可分别完成的任务；前者可先完成，后者等待接口而不轮询。
5. 两个确认点为需求/UI 评审和执行计划。只有实际收到用户决定后，才用 `flow.py approve` 保存用户原话、来源和当前版本；不得预填或代用户批准。内容变化后必须重新核对版本并取得适用确认。轻量合并确认仍须保留两个版本的真实确认记录。
6. 按可独立交付和自测的行为拆分任务，预留同一责任 Agent 返修所需的上下文。小需求可用一条任务，合并研发、必要清理和总体验证。共用稳定契约的任务可分别做，实际前置交付写入依赖。必须一起改动的共享状态或文件宜合并或明确串行。阅读资料、检查版本、执行单条命令属于任务步骤。保留原生 `- [ ] T001 ...` 格式及每任务必需字段。
7. 任务类型按实际需要标记 `研发`、`联调`、`mock清理`、`总体验证`。需要接口时必须有联调任务；使用临时 mock 时必须有清理任务。父需求完成前所有任务均须完成，且当前代码版本有任务测试证据和总体验证证据。不得把 mock 阶段完成当作父需求完成。临时清理只针对本需求专用 mock 代码、数据、切换和配置，不删公共 mock 工具或正式测试替身。
8. 每任务记录状态、下一步、阻塞和证据。任务定义或范围变化后重新检查相关确认及证据。

## 风险与验收

按 [AGENTS.md](../AGENTS.md#交付范围和风险) 识别风险，使用三份原生模板。旧需求没有
`delivery` 时按旧字段读取，不回填任务或伪造确认。新需求必须保留 `delivery: 1`。
轻量任务先准备简版需求、计划、任务，再以 `request-decision ... review --key combined`
展示两个确认点。只有用户明确同意二者才能使用 `approve ... combined`。单独答复仍分步确认。
标准和严格任务沿用分步确认。实施前应先审阅 `check --execution` 的输出。

- 计划确认前，从现有代码、调用方或测试提取受改动影响的原有行为。把触发条件和预期结果写进
  `必须保持`，在同一任务的 `验收标准` 写对应的验证步骤和预期结果。复用已覆盖该行为的验证，
  缺少覆盖时按风险补充针对性用例。验收时在现有证据中记录实测结果和位置。涉及原行为变更时先确认。
- 按每项风险决定是否独立检查，严格任务必查。单仓库内不因其他任务风险高就给所有任务配置独立检查。
- 实施者自测具体行为，主负责人按 `check` 输出补齐缺失或失效的验证，审查者复用有效结果并定向验证反例。
  任务测试覆盖本任务改动、受影响的调用方及应保持的行为。
  优先使用仓库支持的定向命令，构建、类型检查和 Lint 同样按需限定范围。默认不跑全量测试。
  若影响范围无法可靠界定，或仓库只提供更广的必要命令，在计划里说明覆盖缺口和扩大范围的理由。
- 全需求回归统一安排在总体验证。复用当前有效的任务证据，补测任务交叉影响、集成链路和剩余验收项。主负责人
  核对合并后的证据是否覆盖整个需求。轻量单任务可用同一组命令完成这两项职责。
- `lessons` 仅列匹配的已授权经验。主负责人在计划确认前用 `check` 核对适用性。经验不扩大授权。
- 首次独立检查和总体验证完整检查影响范围。标准、严格任务在最近一次审查期间版本稳定、计划与接口上下文相同、
  文件指纹可比且仅任务范围内已有文件内容变化时，优先增量复审。上轮须已批准，或明确完成检查并列出阻塞问题。
  未完成、缺少必要依据、新增或删除文件、外部依赖变化等情况回到完整检查。
- `review_scope.mode=incremental` 仅说明本轮重点。逐项验证上轮阻塞问题、变更文件、受影响调用链及保留行为。
  发现影响扩大或不明、证据不足时改做完整检查。每轮仍需独立给出新结论。按字段提取证据，保留恢复记录的核对，
  不把整份文件指纹和 Git 快照送入模型。
- 审查结论的 `coverage_complete` 表示本轮应查范围已核对完毕，显式为 `false` 时不能批准。被驳回的审查只有在
  该字段明确为 `true`、保留行为核验有依据且阻塞发现完整时，才能指导增量复审。旧版通过记录沿用原有验收条件。
- 新任务独立检查输出需含 `preservation` 核验说明。主负责人在完成任务时给出两项有依据的判断。
  任务标题、行为边界、风险、经验标签均影响计划版本。运行中的验收记录和选模记录不改变计划版本。
  证据过期时，用 `note` 将受影响任务改回测试中并补验证；范围变化先更新计划和确认。

### 验证范围与证据复用

新计划模板使用 `scoped_verification: true`，要求为每条 `验证命令` 声明 `验证范围`。
能独立运行和复用的测试、构建、类型检查及 Lint 分项列出，避免用 `&&` 捆绑。必须顺序执行且共享产物的步骤可保留为一条。
键与已确认命令逐字对应，值按仓库别名列出
影响测试结论的相对路径，包括实现、测试、共享契约、配置和依赖锁文件等实际输入。可声明需求内的多个仓库。
任务的 `范围` 仍限定可改的文件。测试范围中的代码、依赖或环境若无法可靠界定，使用足够覆盖的范围，
并在环境或外部依赖变化后重新核实证据。

```markdown
  - 验证命令：["python -m unittest tests.test_labels","python -m unittest tests.test_links"]
  - 验证范围：{"python -m unittest tests.test_labels":{"app":["src/labels.py","tests/test_labels.py","requirements.lock"]},"python -m unittest tests.test_links":{"app":["src/links.py","tests/test_links.py","requirements.lock"]}}
```

`check` 输出的 `verification.missing_commands` 列出缺失或过期的命令。每条命令必须有最近一次通过记录，
且测试前后代码与输入稳定。复用校验依据所声明的路径、已确认计划和 API 上下文。声明外的相关变化仍需
主负责人判断，脚本不会推断调用关系或外部环境变化。已完成任务的相关代码变化后也须复核验收记录，
需要独立检查的任务按原规则复查。未声明 `验证范围` 的存量任务继续使用原判定。

## 准备需求分支

新需求（`delivery: 1`）按需求名称取简短、可辨识的 Spec Kit 目录名。
`specs/<feature>` 对应本地分支 `codex/<feature>`。计划确认后，主负责人在需求中心执行下列命令。
涉及多个业务仓库时，一次准备所有任务涉及的仓库。旧版需求沿用原流程。

```sh
.venv/bin/python scripts/flow.py prepare-branches specs/<feature>
.venv/bin/python scripts/flow.py check specs/<feature> --execution
```

- 首次准备要求工作区干净、没有同名本地分支。先逐仓库 fetch 最新 `origin/develop` 或
  [已配置的例外](configuration.md#仓库映射)，全部成功后再从各自取得的提交创建并切换本地分支。
  不移动本地基线分支，不推送。新分支默认不跟踪基线。已分配测试线时按目标仓库规范另设上游，
  如果基线要求冲突，先向使用方说明并核对。
- 每个仓库创建成功后立即核对起点，将路径、分支、远端基线和提交号写入本需求
  `evidence/branches.json`。切换中途失败时保留现场，先核对已创建分支，再重跑上述命令。
  同名无证据时停止，不自动覆盖、接管或清理改动。
- 已准备的仓库只核对当前分支和基线提交的祖先关系。接续时不重新拉取或重建分支。
  `check --execution`、`run`、主会话实施及 `complete` 都会检查，缺失证据、切错分支或
  丢失基线时停止。切换后如发现最新代码影响计划或验收，先回写原生文件并重新确认。

## 常用命令

```sh
# 检查需求文件
.venv/bin/python scripts/flow.py check specs/<feature>

# 保存正式确认
.venv/bin/python scripts/flow.py approve specs/<feature> review \
  --quote '<用户原话>' --source '<确认来源>'
.venv/bin/python scripts/flow.py approve specs/<feature> plan \
  --quote '<用户原话>' --source '<确认来源>'

# 仅轻量任务且一次明确批准两个确认点时，用以下命令代替上面两次 approve
.venv/bin/python scripts/flow.py approve specs/<feature> combined \
  --quote '<用户原话>' --source '<确认来源>'

# 模型问答：先写入待确认事项并提醒，随后在当前工具中向使用方提问
.venv/bin/python scripts/flow.py request-decision specs/<feature> T001 \
  --key model-implement --summary '<任务、阶段、实际入口及已知可选项>' \
  --next '<请指定执行入口、模型和可选推理档位>'

# 实际收到答复后保存；不要预填用户原话。独立检查另以 review 阶段记录
.venv/bin/python scripts/flow.py select-model specs/<feature> T001 --phase implement \
  --channel codex-cli --model '<使用方指定模型>' \
  --quote '<用户原话>' --source '<答复来源>'
.venv/bin/python scripts/flow.py select-model specs/<feature> T001 --phase review \
  --channel codex-cli --model '<使用方指定模型>' \
  --quote '<用户原话>' --source '<答复来源>'

# 新需求首次实施前准备业务分支，接续时核对现有分支
.venv/bin/python scripts/flow.py prepare-branches specs/<feature>
.venv/bin/python scripts/flow.py check specs/<feature> --execution

# 执行单个任务的实现、测试或独立检查，模型参数从已保存的人工选择读取
.venv/bin/python scripts/flow.py run specs/<feature> T001 --phase implement \
  --why '<本次执行说明，可省略>'
.venv/bin/python scripts/flow.py run specs/<feature> T001 --phase test \
  --command '<已确认的验证命令>'
.venv/bin/python scripts/flow.py run specs/<feature> T001 --phase review \
  --why '<本次执行说明，可省略>'

# 完成单个任务或父需求
.venv/bin/python scripts/flow.py complete specs/<feature> --task T001 \
  --acceptance '<验收结果及证据位置>' --preserved '<原行为核查结果及证据位置>'
.venv/bin/python scripts/flow.py complete specs/<feature>
```

命令中的 `<...>` 都是占位符，不能原样执行。实际参数由当前任务和仓库规则决定。
需要指定推理档位时，在保存选择时附加 `--effort`；未指定则使用工具默认档位。
独立检查的提问 key 为 `model-review`；同一答复若明确指定相同配置，可在首项命令中
追加 `--also T001:review --also T002:implement`，全部校验通过才一次写入。不同配置分别保存。
`select-model` 只解除同阶段的模型等待，不解除其他待确认问题。同一版本下真正出现新问题时，
可用 `model-implement.<稳定问题标识>` 或 `model-review.<稳定问题标识>` 区分新的问答事件；
同一问题重试继续沿用原 key，不通过更改问题正文或 key 绕过通知去重。
同一任务已有未回答问题时，先处理该问题，再提出另一个问题；脚本拒绝用不同 key 覆盖等待。
`--channel` 记录实际入口，其他工具可使用其真实入口名称，但 `flow.py run` 只消费 `codex-cli`
选择，其他入口依各自工具执行。本命令不会自动接入其他工具。

## 单任务执行规则

主负责人指定任务和阶段。任务责任人读取该任务及其引用的需求条款、UI、接口、相关调用方和目标仓库就近规则，
按需补读直接依赖、公共约定和接续证据。同一责任人负责理解、开发、自测、返修和交付，正式测试继续走
`run --phase test`。轻量任务可由主 Agent 直接负责。任务执行者默认不再派发子 Agent，需要并行执行时由主负责人安排，
先确认依赖满足、文件不冲突且工作区隔离。当前流程中心的执行写锁仍串行。独立检查由主负责人按风险安排。
交付只汇报改动、实测结果、证据和剩余事项。任务执行者不得自行勾选、改需求中心文件、补无关配置、提交或推送。
原生路径检查从中心运行 `.specify/scripts/bash/check-prerequisites.sh --paths-only --json`。
业务或验收不明确时停止并报告。

补充决定先写入对应需求、计划或任务边界。若需要限定本轮工作，可在任务下追加以下可选字段，省略时使用原任务标题和已有依据。

```markdown
  - 本轮目标：只修复已确认的文案差异，保留现有跳转
  - 依据路径：["evidence/decision.md"]
```

路径须指向本需求 evidence 下的稳定文件，使用相对路径，不能引用本轮会持续更新的记录。目标、路径和文件内容都参与计划版本计算。变更后先重新确认计划和适用的模型选择。实施、检查都读取这组约束。依据文件只补充事实，不能覆盖已确认的边界。`--why` 仅记录说明，执行者不会据此获得指令。

CLI 实施最后只输出 JSON 对象，如 `{"status":"delivered","summary":"已改文案并核对跳转，尚待正式测试"}`。`status` 可为 `delivered`、`blocked`、`waiting`、`unknown`。摘要应说明实际变更、验证、未解决问题及下一步。缺少有效结论时按未知交付处理。暂停或等待时先核对现场，需要用户决定时另用 `request-decision` 记录具体问题。重新实施沿用原问题标识与修复计数。

## 外部 Agent 执行

使用方选择外部工具时，由该工具中的实际执行会话运行以下命令。先按上文通过
`select-model` 登记对应阶段的真实入口、模型及可选档位。框架核对声明、保存证据，
由宿主工具启动 Agent 并选择模型。以下命令中的入口必须与登记值一致。仅在已选档位时加 `--effort`。

每个执行会话通过环境变量 `FLOW_SESSION_ID` 提供稳定且唯一的非敏感会话标识。
未设置时沿用 `CODEX_THREAD_ID`。标识由宿主或调用方提供，脚本只能检查一致性。
同一批次开始、结束和恢复使用同一标识，禁止通过更换标识自行审查。
直接执行期间由宿主控制权限，审查者应以只读方式访问业务代码。

```sh
# 实施会话在需求中心执行，按返回的 prompt 和范围完成修改
.venv/bin/python scripts/flow.py direct-start specs/<feature> T001 --channel <入口> --phase implement --model '<型号>'
.venv/bin/python scripts/flow.py direct-end specs/<feature> <批次> --status delivered --summary '<实测摘要>' --changes '<变更清单 JSON>'
.venv/bin/python scripts/flow.py run specs/<feature> T001 --phase test --command '<已确认命令>'

# 需要独立检查时，由另一会话使用审查阶段的入口和型号
.venv/bin/python scripts/flow.py direct-start specs/<feature> T001 --channel <审查入口> --phase review --model '<型号>'
.venv/bin/python scripts/flow.py direct-end specs/<feature> <审查批次> --status delivered --summary '<审查结论 JSON>' --changes '{}'
```

审查结论使用 `approved`、`summary`、`findings`，新版任务另提供 `preservation` 和 `coverage_complete`。
`delivered` 表示交回结论，是否批准由脚本按相同审查规则判定。审查期间发生代码变化时先核对现场。
实施和审查共用下文的变更核对、中断恢复和验收规则。受阻时用 `blocked` 等状态和具体原因结束。

## 主会话直接实施（试用）

仅在使用方明确选择 `main-session`、主会话有可核实的会话标识、具备目标仓库写入权限且无需独立沙箱时使用。原 CLI 通道继续可用。遇到需要更换入口的情况，先取得使用方新选择。下面的占位符均须替换，未指定档位时两个命令都省略 `--effort`。

```sh
.venv/bin/python scripts/flow.py select-model specs/<feature> T001 --phase implement \
  --channel main-session --model '<已指定模型>' --effort '<已指定档位>' \
  --quote '<原话>' --source '<来源>'
.venv/bin/python scripts/flow.py direct-start specs/<feature> T001 \
  --model '<已指定模型>' --effort '<已指定档位>' --problem '<稳定问题标识>'
# 确认开始成功，保留输出中的 attempt_id。主会话对照返回范围和已确认任务实施。
.venv/bin/python scripts/flow.py direct-end specs/<feature> <attempt_id> \
  --status delivered --summary '<改动、验证和剩余问题>' \
  --changes '{"src/example.py":"<核对后的文件 SHA-256>","src/temp.py":"missing"}'
```

- `direct-start` 与 `run` 共用确认、依赖、接口、选模范围和累计限制。开始前检查已有 Git 差异，保留其他人的修改。接续可指定 `--previous`，修复、升级、重规划使用对应标记。主会话不使用原生 `--resume`。
- 只有原会话可以正常结束。逐个比对预期改动和实际差异，再提供相对路径到最终内容 SHA-256 的 JSON 对象。删除填 `missing`，没有内容差异填 `{}`。不得盲目采集全部当前差异作为自己的声明。遇到同文件并发修改、改名或无法确认的差异，保留现场并按[中断恢复](operations.md#主会话中断)处理。
- 直接实施期间，未结束批次阻止其他流程写入。结束时核对本仓库的 HEAD、暂存区、已有文件权限和内容，同时对照本需求内其他仓库的 Git 快照。其他仓库有并发修改时也会暂停核对。
- 占用只对经过本中心脚本的操作生效。快照无法还原中间写入、判断同一文件内每行的作者或覆盖所有忽略文件和构建缓存。需要强制隔离时选用受限执行器。正常结束和中断释放均优先回到原会话，详见[主会话中断](operations.md#主会话中断)。
- 受阻也要结束本批次，使用相应状态并记录原因，再发起需要的确认。成功结束仅表示交付待验证。沿用 `run --phase test`，需要独立检查时按已确认的审查入口使用另一会话直接执行或由 Codex CLI 派发。最后由主负责人核对实际效果与保留行为，用 `complete` 记录验收。不得以本会话自查冒充独立检查。

## 任务与执行

每个子任务仅登记一个责任 Agent。主负责人核对交付、测试和审查证据，
对照用户目标验收改动和应保持的行为。

执行前会保存代码与需求版本指纹。执行后检查：

- 是否有超出任务范围的修改。
- 需求中心文件是否被任务执行者改写。
- Git HEAD 是否保持稳定。
- 原生进程是否已经退出。
- 测试或检查是否对应当前代码版本。

## 完成判定

任务完成需要满足：

- 依赖任务已完成。
- 存在当前代码版本的真实测试通过证据。
- 需要独立检查时，检查已通过且对应当前版本。
- 需要联调或 mock 清理时，相关任务已完成。
- 父需求完成前，所有任务的当前有效证据与总体验证共同覆盖需求改动及其影响范围。

`complete` 只表示开发流程完成，不表示已经上线。

## 版本与确认

需求正文、计划或任务范围变化后，相关版本会变化。旧版本确认和测试证据不能自动沿用；应根据
变化范围重新确认并补足验证。
