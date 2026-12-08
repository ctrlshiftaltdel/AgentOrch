# docs/PROJECT.md — Per-Project Configuration

> 本文件是本规则包仓库自身的适配层（套件演进项目）。其他项目复用本套件时，应复制本包并按各自情况重写本文件。

## 项目身份

- 项目名称：`Agent-Orchestration Starter Kit`
- 一句话目标：在安全边界内以尽可能少的人工干预，让多 Agent 推进同一个软件项目可追踪、可审查、可恢复；核心闭环（计划 → 真实 Agent 执行 → 验证 → 独立审查 → 安全合并）是目标，尚未交付。
- 现有项目 / 新项目：现有项目（本仓库即规则包本体）
- 本地主分支：`main`
- 语言 / 框架 / 运行方式：Python 3 标准库（scripts/）；Markdown 规则与提示词文档；无运行时服务。
- 重要设计 / 需求文件：`docs/charter.md`（演进章程）、`AGENTS.md`（权威契约）

## 范围与安全

- 允许改动路径：`AGENTS.md`、`LICENSE.md`、`VERSION.md`、`docs/orchestration.md`、`editions/`、`templates/`、`docs/`、根 `README.md`、`scripts/validate_kit.py`、`scripts/batch_delivery.py`、`scripts/delivery_risk.py`、`scripts/build_release.py`、`scripts/check_drift.py`、`scripts/report_metrics.py`、`scripts/run_delivery_scenarios.py`、`tests/`、`.github/`、`release/README.md`（`release/*.zip` 除外）
- 永远禁止改动路径 / 文件：`LICENSE.md`。`.orchestration/` 是历史只读归档目录，不是可提交源码：禁止手工编辑、替换或删除其中的归档文件；禁止把该目录提交或打进发行包（SQLite 任务调度器与 `scripts/orchestrator.py` 已于 #321 退场删除）。
- 授权记录（2026-10-12）：授权人=项目所有者；授权范围=该轮质量修复；限缩说明=本次授权仅覆盖当轮，不改变后续任务的默认边界。
- 秘密与隐私文件模式：`.env*`、`*token*`、`*secret*`、个人绝对路径
- 破坏性操作和迁移政策：`.orchestration/` 保持历史只读归档，禁止手工修改或删除，也不再把任务状态写回本地 SQLite；所有活动任务状态仅写入 GitHub Issue / PR。
- 历史维护写入边界（已随 `scripts/orchestrator.py` 删除而关闭，Issue #321）：原 2026-10-30（Issue #204）批准的边界仅授权调用旧 `backup` 命令向 `.orchestration/backups/` 写入副本；`scripts/orchestrator.py` 退场后不再执行本地归档备份写入，也不授权手工 DML、替换或删除 `.orchestration/` 中的既有归档与备份。
- 新依赖政策：禁止引入任何第三方依赖（保持纯标准库，保证可移植）
- 需要人工批准的变化：角色权限模型改动、AGENTS.md 契约语义变化、破坏 CLI 兼容性的改动

## 验证命令

每条命令已在本机真实探测（Python 路径按机器调整；文档中以 `python` 指代）。

- 快速测试：`python scripts/validate_kit.py`
- 完整回归：`python -m unittest discover -s tests`
- 静态检查 / 类型检查：`python -m py_compile scripts/validate_kit.py`（零依赖语法检查；不引入第三方依赖）
- 构建 / 打包：不适用（无构建产物）
- 手工 / UI 冒烟检查：按新提示词走一遍空目录启动冒烟
- 合并后必做：快速测试 + 完整回归 + 静态检查（命令见上），这三项构成完整的合并后验证集合。原 `.orchestration/state.sqlite3` 归档备份步骤已随 `scripts/orchestrator.py` 退场删除（#321），合并后不再执行本地 `backup` 或访问 `.orchestration/`。
- 合并后验证 profile（2026-10-31 项目所有者授权，Issue #188）：每个 HEAD 的必需检查仍必须真实通过；`L2` / `L3` 与合并后验证保留完整回归，`L0` / `L1` 的 pull request 运行按 CI 风险分层只跑增量检查（见 `docs/README.md` 7.1 与 `kit/orchestration.md` 4.2），不得被描述成“全套通过”。默认集合是快速测试 + 完整回归 + 静态检查（不再包含已退场的本地归档 `backup`）。唯一授权减项仅当 `verification_profile` 精确等于 `risk_pilot` 且调用者用 `python scripts/verification_profile.py --evidence <json>` 显式证明变更为 L0 时生效：此时合并后集合可以不含 `python -m unittest discover -s tests`，但仍必须含 `python scripts/validate_kit.py` 与 `python -m py_compile scripts/validate_kit.py`。
- 上述减项的关闭条件：证明缺失或不可判定、`executable_doc` / `policy` / `contract` / `uncertainty_l3` 任一为真，或任一路径命中 `docs/orchestration.md`、`kit/`、`.github/workflows/`、`docs/PROJECT.md`、`docs/PLAN.md`、`AGENTS.md`、`editions/`、`scripts/`（含尝试在原路径恢复已退场的 `scripts/orchestrator.py`）、`release/`、`templates/`、`VERSION.md` 时，仍执行完整回归。L1 / L2 / L3、发布、安全、权限、身份、迁移、锁与状态机相关检查一律不减。
- 回退：把 `verification_profile` 改回 `strict`（或删除该键）即恢复唯一的默认完整集合，不需要改代码。

## 运行配置

本文件的 `edition` 键是底座选择的**唯一权威来源**，不存在“缺省底座”。

- `edition`：`github`
- `verification_profile`：`risk_pilot`
- 上面 `verification_profile` 的回退：改回 `strict` 或删除该键（2026-10-31 起，Issue #188）。
- （可选）`architecture_contract_path`：架构契约文件路径，默认 `docs/architecture/contract.json`。**不配置等价于 `OFF`（只读诊断，不阻断）**；配置了但文件缺失属于配置错误，检查器失败关闭。检查器与能力边界见 `docs/self-improvement/architecture-checker.md`。
- 本地 CLI 边界：旧 `scripts/orchestrator.py`（SQLite 任务调度器与归档维护 CLI）已于 #321 彻底删除，仓库不再提供本地任务调度或归档写入命令。设计目标模板初始化改由 `python scripts/validate_kit.py --init-plan` 承担（仅从 `templates/plan.md` 复制生成 `docs/PLAN.md`，不覆盖已有文件、拒绝遗留根 `PLAN.md`，也不创建 `.orchestration/` 状态）。`edition` 缺失、为空、非法或为已退场的 `local` 时一律失败关闭并报出实际值与修复位置（本文件 + 键名），不写入任何状态；任务登记与调度全部由 GitHub Issue / PR 承载。完整说明见 `docs/README.md` 第 3、6 节。
- 并发策略：**按机器余量动态决定，不设固定上限**。派发前观察 CPU / 内存 / 磁盘 / 测试资源争用，有余量即可并行；同一 worktree 同一时刻只允许一个测试进程。把「本机实测可承载并发」作为参考记录，而不是规则常量。
- 本地私有目录：`.local/`（`.env`、机器信息、发布扫描规则），永不入库、永不打包。

## 底座切换记录

- 2026-12-08：删除 `scripts/orchestrator.py`、`tests/test_orchestrator.py` 与合并后 `backup` 硬依赖（Issue #321，`v4.0.0` Phase 2）；`init-plan` 能力并入 `scripts/validate_kit.py --init-plan`，`.orchestration/` 保持历史只读归档、不再由套件脚本访问或备份。
- 2026-11-29：`local` 底座从主线与下一代安装包退场（项目所有者 2026-11-23 决定，Issue #280）。主线 CLI、批次入口与发行入口不再提供 SQLite 任务调度；受支持的底座只有 `github`。既有 local 安装固定在 Release `v2.0.0`，迁移/回退见 `kit/orchestration.md` 第 6 节。
- 2026-10-22：`local` → `github`（一次性、单向；切换后只写 Issue / PR，不双写）。
  - 切换点：`main` @ `60252f2805cfd9a7f04e99732711467a79c2ac3f`。
  - 决定与执行：项目所有者在 Issue #4 决定；Master 执行切换，具体改动由 Issue #4 的任务分支 `task/4-edition-authority` 的 PR 落地。
  - 本地任务库归档：`.orchestration/state.sqlite3` 转为**只读归档**，不再作为活动任务状态写入，且不得手工修改（T-701…T-707 共 7 个任务全部 `VERIFIED`，无活动锁）；切换点之后新建或推进的任务状态只记在 Issue / PR 上。
  - 归档备份：`.orchestration/backups/state-20261022-173524.sqlite3`（切换当日留存的历史副本；原 `backup` 命令已随 #321 删除 `scripts/orchestrator.py` 而退场）。
  - 回退：本套件不提供自动回退；如需回退由项目所有者单独立项。

## 本地工作流

- 分支命名：`task/<ID>-<short-name>`
- Worktree 根目录：`.worktrees/`
- 工作目录要求：一个执行实例一个 Worktree；不共享可写工作区。
- 默认审查修复上限：`3`（只有用户显式修改此值才可改变）
- 本地证据保留方式：GitHub Issue / PR 评论与 CI 运行记录为权威载体；临时本地日志放仓库外或 `.local/`（日志中需脱敏，不写入 `.orchestration/`）。
- 备份策略：以 Git 远端仓库与 GitHub Issue / PR 为持久化载体；历史 `.orchestration/` 归档保持只读，不再执行本地 `backup`。

## 通用性要求（本包特有约束）

本仓库的所有 `prompts/`、`templates/` 与规则文档是**可复用产出**：内容必须保持项目无关（不引用本仓库特有的路径、任务 ID 或某次演进决策）；演进决策与背景只写入 `docs/charter.md` 与任务记录。示例中的命令用 `python` 指代解释器路径。

## 新项目启动产物

最少应建立：项目章程 / 范围与非目标、关键假设、架构决策记录（若适用）、目录结构、首个可运行垂直切片、验证方式和后续任务路线。按项目规模调整；不要求为了模板完整而过度文档化。

计划分两层：本仓库的 `docs/PLAN.md` 是**设计目标权威**（为什么做、做到什么程度、原则与边界；1.4 起从根目录迁入），`templates/plan.md` 只用于初始化复制；阶段目标、任务顺序与状态在 [`docs/implementation-plan.md`](implementation-plan.md)，它是阶段计划权威。两者冲突时以 `docs/PLAN.md` 的设计目标为准，停下对齐，不得各写一套。
