# AgentOrch 阶段计划（当前推进指针）

> 本文件记录阶段顺序与已知状态；设计目标和边界见 [PLAN.md](PLAN.md)，规则定义见 [编排契约](../kit/orchestration.md)。Issue / PR 是任务状态与证据来源，关闭不等于完成。状态以查询时的载体为准。

## 当前状态与次序（2026-12-07）

| 任务 | 状态 |
|---|---|
| [#250](https://github.com/ctrlshiftaltdel/AgentOrch/issues/250) 与 [#230](https://github.com/ctrlshiftaltdel/AgentOrch/issues/230) | **P0，收口推进中**：连续双批实机闭环（AC4/AC5，[#268](https://github.com/ctrlshiftaltdel/AgentOrch/issues/268) / [#269](https://github.com/ctrlshiftaltdel/AgentOrch/issues/269)）与 `v3.0.0` 正式发行资产实测（AC6）均已完成；剩余开放项为 **AC7（真实下游成本/效率对照）** 与下游长期连续交付验证。 |
| [#314](https://github.com/ctrlshiftaltdel/AgentOrch/issues/314)（`v3.1.0` 发布） | **`VERIFIED` / 已发布**：PR [#315](https://github.com/ctrlshiftaltdel/AgentOrch/pull/315) 合并 `d86dea6d68d798db14327aff6fae51102f12bab7`；[Release v3.1.0](https://github.com/ctrlshiftaltdel/AgentOrch/releases/tag/v3.1.0)（`AgentOrch-3.1.0.zip`，930,666 bytes，SHA256 `1e61997ecf3f5bed7514c843738547c7776c09022ee8ceca2ce5395c2ece820e`，Format `1.7`，随包必需文件 131 个）。同批 [#316](https://github.com/ctrlshiftaltdel/AgentOrch/issues/316)（四平台 CI 的 racy-git 修复）经 PR [#318](https://github.com/ctrlshiftaltdel/AgentOrch/pull/318) 合并 `6e25c8b`，`VERIFIED`。 |
| [#300](https://github.com/ctrlshiftaltdel/AgentOrch/issues/300)、[#308](https://github.com/ctrlshiftaltdel/AgentOrch/issues/308)、[#309](https://github.com/ctrlshiftaltdel/AgentOrch/issues/309)、[#310](https://github.com/ctrlshiftaltdel/AgentOrch/issues/310) | **已收口**：#308（PR [#312](https://github.com/ctrlshiftaltdel/AgentOrch/pull/312) 合并 `d69f541`，登记前防重复派发 + 可选 `trigger_source`）；#309（PR [#313](https://github.com/ctrlshiftaltdel/AgentOrch/pull/313) 合并 `c5e5295`，G5 产物实检与 Git blob 哈希口径）；#310（PR [#311](https://github.com/ctrlshiftaltdel/AgentOrch/pull/311) 合并 `eb022db`）；#300 三项建议全部落地并关闭。 |
| [#191](https://github.com/ctrlshiftaltdel/AgentOrch/issues/191) / [#195](https://github.com/ctrlshiftaltdel/AgentOrch/issues/195) | **后续**：主动发行节奏与同版本交付验证；常规发版仍按 #192 须所有者逐次明确授权。2026-12-07 起发行范围只含单一 Kit 发行包，原 DeepSeek Harness 双资产要求已随取消而移除（见下方 #160 行）。 |
| [#280](https://github.com/ctrlshiftaltdel/AgentOrch/issues/280) 与 [#281](https://github.com/ctrlshiftaltdel/AgentOrch/issues/281) | **已完成 / 已发布**：`local` 底座已从主线退场（PR [#298](https://github.com/ctrlshiftaltdel/AgentOrch/pull/298)）；GitHub-only 大版本 [Release v3.0.0](https://github.com/ctrlshiftaltdel/AgentOrch/releases/tag/v3.0.0) 已于 2026-11-29 发布（tag → `90a705a`，Format 保持 `1.7`）。既有 `local` 安装固定在 `v2.0.0`。 |
| [#303](https://github.com/ctrlshiftaltdel/AgentOrch/issues/303)、[#301](https://github.com/ctrlshiftaltdel/AgentOrch/issues/301)、[#305](https://github.com/ctrlshiftaltdel/AgentOrch/issues/305)、[#306](https://github.com/ctrlshiftaltdel/AgentOrch/issues/306) | **已收口（`v3.0.0` 后主线进展）**：#303（CI 日期炸弹修复，PR [#304](https://github.com/ctrlshiftaltdel/AgentOrch/pull/304) 合并 `be75116`）；#301（内置 `zcode` 命令执行体适配器，PR [#302](https://github.com/ctrlshiftaltdel/AgentOrch/pull/302) 合并 `4ab202a`）；#305（`zcode` 失败保留脱敏 stderr 尾部，PR [#307](https://github.com/ctrlshiftaltdel/AgentOrch/pull/307) 合并 `e2217cd`）；#306（macOS 15 分钟取消经检查日志查明为外部托管 arm64 runner 分配容量故障，按所有者确认关闭）。 |
| [#240](https://github.com/ctrlshiftaltdel/AgentOrch/issues/240) | **已关闭**：针对过期 CI 的修复 PR [#241](https://github.com/ctrlshiftaltdel/AgentOrch/pull/241) 已合并（`72e45c8`），四平台 CI 通过。 |
| [#179](https://github.com/ctrlshiftaltdel/AgentOrch/issues/179) | **后续，真实运行时待验证**：实际权限拒绝与上下文隔离链路仍需真实证据；历史 PR [#231](https://github.com/ctrlshiftaltdel/AgentOrch/pull/231) 已关闭，不表示该链路已交付。 |
| [#181](https://github.com/ctrlshiftaltdel/AgentOrch/issues/181) | **延期**：在 #179 后再评估。 |
| [DeepSeek Harness 计划](https://github.com/ctrlshiftaltdel/AgentOrch/issues/160)（[#160](https://github.com/ctrlshiftaltdel/AgentOrch/issues/160)、[#163](https://github.com/ctrlshiftaltdel/AgentOrch/issues/163)–[#167](https://github.com/ctrlshiftaltdel/AgentOrch/issues/167)） | **`CANCELED`**（`not planned`，2026-12-07 项目所有者决定：目标为通用 Agent Skill，不再考虑单一运行时针对性版本）。这些任务不是完成；历史设计保留供追溯，见 [设计文档](design/deepseek-harness-agent-role-tools.md)。 |
| [#154](https://github.com/ctrlshiftaltdel/AgentOrch/issues/154) | 历史文档一致性门任务已关闭；具体结论以任务记录为准，不列入当前优先队列。 |
| [#317](https://github.com/ctrlshiftaltdel/AgentOrch/issues/317) | **`IN_PROGRESS`**：文档口径对齐（通用 Agent Skill 方向、取消 DeepSeek Harness、`v3.1.0` 已发布、`v4.0.0` 路线）；仅改文档，不实现任何 `v4.0.0` 内容。 |
| [#319](https://github.com/ctrlshiftaltdel/AgentOrch/issues/319)（`v4.0.0` 阶段 1a） | **`OPEN` / `PLANNED`**：`check_scope` 与 `report_metrics` 脱离 SQLite。 |
| [#320](https://github.com/ctrlshiftaltdel/AgentOrch/issues/320)（`v4.0.0` 阶段 1b） | **`OPEN` / `PLANNED`**：`delivery_scenarios` 脱离 SQLite，并退役 `autonomous_delivery`；依赖 #319。 |
| [#321](https://github.com/ctrlshiftaltdel/AgentOrch/issues/321)（`v4.0.0` 阶段 2） | **`OPEN` / `PLANNED`**：移除 `scripts/orchestrator.py` 与 `.orchestration/` 备份边界，把 `init-plan` 并入 `validate_kit.py`；依赖 #320。 |
| [#322](https://github.com/ctrlshiftaltdel/AgentOrch/issues/322)（`v4.0.0` 阶段 3） | **`OPEN` / `PLANNED`**：移除 `editions/` 与 `edition` 键，把 6 份随包规则文档合并到 `kit/`，删除 `docs/orchestration.md`，Format 升至 `2.0` 并发布 `v4.0.0`；依赖 #321。 |

## 下一阶段重点（2026-12 起）

1. **`v4.0.0`（`Format 2.0`，纯 GitHub 原生）**：按 2026-12-07 项目所有者决定，顺序为 #319 → #320 → #321 → #322（见上表）；#317 完成前后均**尚未实现**，不得把 `v4.0.0` 写成已交付。`v3.1.0` 已发布（#314 `VERIFIED`）。
2. **核心脚本减债与下游批次实证（待另行排期）**：按职责拆分超长单文件（`scripts/batch_delivery.py`、`scripts/update_agentorch/workspace.py`），清理 `#280` 遗留的退役文档引用（`docs/testing/delivery-regression-scenarios.md`、`docs/design/verification-planner-b-contract.md`），并在后续获授权的下游批次试点中补齐 #250 AC7 实测数据。

## local 底座退场与 v3.0.0 归档摘要（#280 / #281）

- 2026-11-29 起主线与发行包只提供 `github` 底座，`local`（SQLite 任务调度）固定于已验证的 Release `v2.0.0`（`AgentOrch-2.0.0.zip`）；迁移与干净安装路径见 [docs/upgrade.md](upgrade.md) §18 与 [kit/orchestration.md](../kit/orchestration.md) 第 6 节。
- `v3.0.0` 发行资产 `AgentOrch-3.0.0.zip`（926,180 bytes，SHA256 `e94d04b5082a2bc10ee94a8b74c70b43d9cd409cd99e79e871d067c4f6f3b198`）已通过隔离安装、无库 `init-plan` 与退场指引实测。
- 遗留文档清理项（非阻塞，后续择机处理）：`docs/testing/delivery-regression-scenarios.md` 的退役场景表与 `docs/design/verification-planner-b-contract.md` 中的历史 `editions/local/master.md` 样例路径。

## 产品方向与 v4.0.0 路线（2026-12-07，项目所有者）

- 目标形态是**通用 Agent Skill**，不再考虑单一运行时的针对性独立版本；DeepSeek Harness 计划（#160、#163–#167）按 `not planned` 取消，不是完成。
- `v4.0.0` 将彻底移除遗留 `local` 底座、SQLite 归档、`scripts/orchestrator.py` 与 `scripts/autonomous_delivery.py`，取消 `editions/` 与 `edition` 键，把 6 份随包规则文档合并到 `kit/`，删除 `docs/orchestration.md` 指针。上述内容由 #319–#322 跟踪，当前均未实现。

## 边界与证据

- 对外部项目操作、实质扩大安全权限、不可逆迁移须单独确认。
- 保留真实测试、独立审查、绑定当前 head 的证据和可恢复状态；未执行、未知或失败不得计为通过。合并与合并后验证仍遵循 [编排契约](../kit/orchestration.md) 和 [项目配置](PROJECT.md)。
- 真实下游的批次交付成本与人工交接对照仍为 **UNKNOWN**（待 #250 AC7 实测），不据此宣称效率收益。

## 历史追溯

- [#229](https://github.com/ctrlshiftaltdel/AgentOrch/issues/229) 已关闭为取消（not planned），不是完成；其历史提案 PR [#234](https://github.com/ctrlshiftaltdel/AgentOrch/pull/234) 已关闭，保留供追溯。
- [#263](https://github.com/ctrlshiftaltdel/AgentOrch/issues/263) 的终止流与工作树契约见 [docs/design/batch-tool-stop-and-worktree-contracts.md](design/batch-tool-stop-and-worktree-contracts.md)，后续 AC4/AC5 连续双批实机验收记录在 [#250](https://github.com/ctrlshiftaltdel/AgentOrch/issues/250) 与 [#268](https://github.com/ctrlshiftaltdel/AgentOrch/issues/268) / [#269](https://github.com/ctrlshiftaltdel/AgentOrch/issues/269)。
- 早期阶段及发行记录见 [Releases](https://github.com/ctrlshiftaltdel/AgentOrch/releases)、[自我完善计划](self-improvement-and-update-plan.md) 和 [升级记录](upgrade.md)；具体任务事实回查 Issue / PR，不将历史结果冒充当前验证。
