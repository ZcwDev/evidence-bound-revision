# DSH Research Plugin Scorecard & Audit Calibration

本参考表依据 `challenge-cc48cba0/task/task.md` 的官方评选流程、100 分评分标准与三项交付要求制定，并与 `scripts/plugin_audit.py` 的确定性门禁保持严格一致。

## 1. 官方 100 分评分维度校准

| 评分维度 (`rubric_assessment` 键) | 满分 | 细分项与评委核查依据 | 审计门禁约束 |
| --- | --- | --- | --- |
| `research_problem_and_value`（科研问题与插件价值） | 30 | **真实困难（15）**：原始材料能说明研究内容、原做法卡点及对后续研究的影响。<br>**开发理由（15）**：结合原做法说明待改进环节及所选形态（Skill / Agent / 工作台）的适配性。 | 分值须落在 `[0, 30]`，并附可追溯的原始材料相对路径与 SHA-256。 |
| `plugin_capability_and_reliability`（插件解决问题的能力） | 30 | **新增能力（15）**：能在 DSH 中完成具体科研操作，评委可核对输入材料与产物。<br>**结果可靠（15）**：结果可回溯到原材料或独立参照核对，换一份适用材料仍可复现。 | 分值须落在 `[0, 30]`；`check_claims` 输出的 `source_sha256` 必须与磁盘 CSV 一致；禁止伪造工具运行输出。 |
| `real_usage_and_benefit`（真实使用与科研收益） | 40 | **实际使用（20）**：有材料证明插件产物已用于本人实际研究环节。<br>**实际改善（20）**：相较原做法可核实质量提升、错误或工作量下降，计入准备与复核成本后仍成立。 | **硬性零分规则**：若 `usage_evidence_level` 为 `demo_only` 或 `missing`（仅有演示样例，缺少本人真实科研使用证据），此项得分**必须为 `0`**。 |

## 2. 演示样例与真实科研使用证据分级（`usage_evidence_level`）

- `verified_real_usage`：存在至少一份非合成（`synthetic: false`）且不位于 `example/` 或 `examples/` 目录下的实际科研产物文件，且磁盘文件存在、SHA-256 校验通过。
- `demo_only`：仅有合成或脱敏演示样例（如 `example/`），可用于验证插件确定性能力，但不得冒充真实科研使用证据；在 `result.json` 中必须触发 `real_usage_evidence_missing` 不确定性并将 `status` 降级为 `partial` 或 `insufficient_evidence`。
- `missing`：既无实际使用产物也无可用对照证据；`real_usage_and_benefit` 必须计 `0` 分。

## 3. 官方交付清单（对应 `verify-plugin` 与 `inventory`）

1. **插件文件**：符合 DeepSeek Harness（DSH）插件规范的完整文件（含带有效 YAML frontmatter 的 `SKILL.md` 及确定性执行脚本 `scripts/check_claims.py`、`scripts/plugin_audit.py`）。仅允许 UTF-8 文本扩展名（`.md` / `.py` / `.json` / `.jsonl` / `.txt` / `.csv`），禁止符号链接与空文件。
2. **脱敏样例与实际产物**：清晰标注合成样例与真实科研产物边界；所有文件引用须采用可移植相对路径并附 64 位 SHA-256。
3. **使用说明（`README.md`）**：必须写明实测 DSH 版本、安装与配置步骤、插件启动与调用入口、样例跑通与结果核对方法，以及已有作品的复用来源与改进说明。

## 4. 工具运行状态与零伪造规则（`tool_runs`）

| `status` | 含义 | 允许字段约束 |
| --- | --- | --- |
| `executed` | 命令已真实执行完成 | 输入与输出路径须为可移植相对路径且存在于磁盘；声明的 `output_sha256` 须与磁盘一致。 |
| `failed` | 命令已执行但返回非零退出码 | 如实记录非零 `exit_code` 与错误原因，不得标为通过。 |
| `blocked_missing_credential` | 因缺少模型/API 凭据（如 `MISSING_CREDENTIAL`）被阻断 | 禁止 `exit_code: 0`、`model_invoked: true` 或任何伪造 `output_sha256` / `stdout_excerpt`；须同步记录 `missing_credential` 不确定性。 |
| `blocked_unavailable` | DSH 运行时或外部服务不可用 | 禁止 `exit_code: 0`、`model_invoked: true` 或伪造输出；须同步降级 `status`。 |
| `not_executed` | 尚未执行 | 禁止 `exit_code: 0`、`model_invoked: true` 或伪造输出。 |

## 5. 结构化不确定性分型（`uncertainties`，由 `verify-result` 强制校验）

每条不确定性必须为包含 `type`、`description` 与非空 `affected_items` 字符串列表的 JSON 对象：

- `dsh_runtime_unavailable`：本地或隔离环境缺少可运行的 DSH 宿主二进制（触发 `partial` / `insufficient_evidence`）。
- `missing_credential`：缺少模型或外部 API 凭据（如 `MISSING_CREDENTIAL`），无法执行端到端模型调用（触发 `partial` / `insufficient_evidence`）。
- `real_usage_evidence_missing`：当前仅含合成/演示样例，缺少本人在真实课题中的使用产物（触发 `partial` / `insufficient_evidence` 与 `real_usage_and_benefit = 0`）。
- `external_service_unavailable`：依赖的外部接口或在线服务不可达（触发 `partial` / `insufficient_evidence`）。
- `source_unit_unverified`：原始 CSV 缺少单位列或操作数单位未证实，无法自动确认单位一致性。
- `scope_limit`：核验范围仅覆盖指定文件子集或离线确定性内核。
- `dependency_unverified`：未在目标 DSH 版本的完整依赖栈下做全量回归。
- `benchmark_baseline_missing`：缺少与原手工做法的耗时或错误率对照基线。
