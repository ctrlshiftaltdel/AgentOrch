# AgentOrch 阶段计划（当前推进指针）

> 本文件记录阶段顺序与已知状态；设计目标和边界见 [PLAN.md](PLAN.md)，规则定义见 [编排契约](../kit/orchestration.md)。Issue / PR 是任务状态与证据来源，关闭不等于完成。状态以查询时的载体为准。

## 当前状态与次序（2026-12-02）

| 任务 | 状态 |
|---|---|
| [#250](https://github.com/ctrlshiftaltdel/AgentOrch/issues/250) 与 [#230](https://github.com/ctrlshiftaltdel/AgentOrch/issues/230) | **P0，收口推进中**：连续双批实机闭环（AC4/AC5，[#268](https://github.com/ctrlshiftaltdel/AgentOrch/issues/268) / [#269](https://github.com/ctrlshiftaltdel/AgentOrch/issues/269)）与 `v3.0.0` 正式发行资产实测（AC6）均已完成；剩余开放项为 **AC7（真实下游成本/效率对照）** 与下游长期连续交付验证（计划在 TalkDND 升级 `v3.1.0` 后以真实批次试点取证）。 |
| [#300](https://github.com/ctrlshiftaltdel/AgentOrch/issues/300) → [#308](https://github.com/ctrlshiftaltdel/AgentOrch/issues/308)、[#309](https://github.com/ctrlshiftaltdel/AgentOrch/issues/309) | **进行中（`v3.1.0` 准备）**：TalkDND 首日采用 `3.0.0` 的三项反馈已拆为可执行任务——#308（登记前防重复派发检查 + `trigger_source` 可选记录）、#309（G5 提交产物实检与 Git blob 字节哈希口径）；反馈中提及的 90 天时钟夹具修复已由 #303 合入 `main`。 |
| [#191](https://github.com/ctrlshiftaltdel/AgentOrch/issues/191) / [#195](https://github.com/ctrlshiftaltdel/AgentOrch/issues/195) | **待执行（`v3.1.0` 试点）**：在 #308 / #309 收口后，汇合 `v3.0.0` 后的已合入改动（#303、#301、#305、#308、#309）准备 `v3.1.0` 发布。 |
| [#280](https://github.com/ctrlshiftaltdel/AgentOrch/issues/280) 与 [#281](https://github.com/ctrlshiftaltdel/AgentOrch/issues/281) | **已完成 / 已发布**：`local` 底座已从主线退场（PR [#298](https://github.com/ctrlshiftaltdel/AgentOrch/pull/298)）；GitHub-only 大版本 [Release v3.0.0](https://github.com/ctrlshiftaltdel/AgentOrch/releases/tag/v3.0.0) 已于 2026-11-29 发布（tag → `90a705a`，Format 保持 `1.7`）。既有 `local` 安装固定在 `v2.0.0`。 |
| [#303](https://github.com/ctrlshiftaltdel/AgentOrch/issues/303)、[#301](https://github.com/ctrlshiftaltdel/AgentOrch/issues/301)、[#305](https://github.com/ctrlshiftaltdel/AgentOrch/issues/305)、[#306](https://github.com/ctrlshiftaltdel/AgentOrch/issues/306) | **已收口（`v3.0.0` 后主线进展）**：#303（CI 日期炸弹修复，PR [#304](https://github.com/ctrlshiftaltdel/AgentOrch/pull/304) 合并 `be75116`）；#301（内置 `zcode` 命令执行体适配器，PR [#302](https://github.com/ctrlshiftaltdel/AgentOrch/pull/302) 合并 `4ab202a`）；#305（`zcode` 失败保留脱敏 stderr 尾部，PR [#307](https://github.com/ctrlshiftaltdel/AgentOrch/pull/307) 合并 `e2217cd`）；#306（macOS 15 分钟取消经检查日志查明为外部托管 arm64 runner 分配容量故障，按所有者确认关闭）。 |
| [#240](https://github.com/ctrlshiftaltdel/AgentOrch/issues/240) | **已关闭**：针对过期 CI 的修复 PR [#241](https://github.com/ctrlshiftaltdel/AgentOrch/pull/241) 已合并（`72e45c8`），四平台 CI 通过。 |
| [#179](https://github.com/ctrlshiftaltdel/AgentOrch/issues/179) | **后续，真实运行时待验证**：实际权限拒绝与上下文隔离链路仍需真实证据；历史 PR [#231](https://github.com/ctrlshiftaltdel/AgentOrch/pull/231) 已关闭，不表示该链路已交付。 |
| [#181](https://github.com/ctrlshiftaltdel/AgentOrch/issues/181) 与 [DSH](https://github.com/ctrlshiftaltdel/AgentOrch/issues/160) | **延期**：#181 在 #179 后再评估；[#163](https://github.com/ctrlshiftaltdel/AgentOrch/issues/163) 已重标 P2 / 延期，运行时仍阻塞且能力尚未实测。历史设计见 [设计文档](design/deepseek-harness-agent-role-tools.md)。 |
| [#154](https://github.com/ctrlshiftaltdel/AgentOrch/issues/154) | 历史文档一致性门任务已关闭；具体结论以任务记录为准，不列入当前优先队列。 |

## 下一阶段重点（2026-12 起）

1. **`v3.1.0` 基线收口**：完成 #308、#309 并发布 `v3.1.0`，让 TalkDND 通过标准更新路径获得 `zcode` 适配器、日期炸弹修复与 #300 反馈改进。
2. **下游批次交付实战（收口 #250 AC7 / #230）**：解决 `zcode` 适配器在 L1/L2 独立审查端的衔接（混合模式或只读隔离审查契约），在 TalkDND 启用 `batch_delivery.py` 完成真实批次试点，并以真实样本对比单任务 PR 成本与人工交接次数。
3. **核心脚本减债**：按职责拆分超长单文件（`scripts/batch_delivery.py`、`scripts/update_agentorch/workspace.py`），并清理 `#280` 遗留的退役文档引用（`docs/testing/delivery-regression-scenarios.md`、`docs/design/verification-planner-b-contract.md`）。

## local 底座退场与 v3.0.0 归档摘要（#280 / #281）

- 2026-11-29 起主线与发行包只提供 `github` 底座，`local`（SQLite 任务调度）固定于已验证的 Release `v2.0.0`（`AgentOrch-2.0.0.zip`）；迁移与干净安装路径见 [docs/upgrade.md](upgrade.md) §18 与 [kit/orchestration.md](../kit/orchestration.md) 第 6 节。
- `v3.0.0` 发行资产 `AgentOrch-3.0.0.zip`（926,180 bytes，SHA256 `e94d04b5082a2bc10ee94a8b74c70b43d9cd409cd99e79e871d067c4f6f3b198`）已通过隔离安装、无库 `init-plan` 与退场指引实测。
- 遗留文档清理项（非阻塞，后续择机处理）：`docs/testing/delivery-regression-scenarios.md` 的退役场景表与 `docs/design/verification-planner-b-contract.md` 中的历史 `editions/local/master.md` 样例路径。

## 边界与证据

- 对外部项目操作、实质扩大安全权限、不可逆迁移须单独确认。
- 保留真实测试、独立审查、绑定当前 head 的证据和可恢复状态；未执行、未知或失败不得计为通过。合并与合并后验证仍遵循 [编排契约](../kit/orchestration.md) 和 [项目配置](PROJECT.md)。
- 真实下游的批次交付成本与人工交接对照仍为 **UNKNOWN**（待 #250 AC7 实测），不据此宣称效率收益。

## 历史追溯

- [#229](https://github.com/ctrlshiftaltdel/AgentOrch/issues/229) 已关闭为取消（not planned），不是完成；其历史提案 PR [#234](https://github.com/ctrlshiftaltdel/AgentOrch/pull/234) 已关闭，保留供追溯。
- [#263](https://github.com/ctrlshiftaltdel/AgentOrch/issues/263) 的终止流与工作树契约见 [docs/design/batch-tool-stop-and-worktree-contracts.md](design/batch-tool-stop-and-worktree-contracts.md)，后续 AC4/AC5 连续双批实机验收记录在 [#250](https://github.com/ctrlshiftaltdel/AgentOrch/issues/250) 与 [#268](https://github.com/ctrlshiftaltdel/AgentOrch/issues/268) / [#269](https://github.com/ctrlshiftaltdel/AgentOrch/issues/269)。
- 早期阶段及发行记录见 [Releases](https://github.com/ctrlshiftaltdel/AgentOrch/releases)、[自我完善计划](self-improvement-and-update-plan.md) 和 [升级记录](upgrade.md)；具体任务事实回查 Issue / PR，不将历史结果冒充当前验证。
