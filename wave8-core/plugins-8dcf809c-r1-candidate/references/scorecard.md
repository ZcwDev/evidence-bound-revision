# 科研协作插件官方评分校准与审计规范（Scorecard & Honesty Gate）

本参考文档对齐 `challenge-8dcf809c`（「科研协作插件：改进课题组的科研协作流程」）官方 100 分评审维度、零分红线与 `scripts/collab_audit.py` 的确定性校验规则。

## 1. 官方 100 分评审维度与核对要点

| 评分维度 | 分值 | 子项与评审依据 | 插件交付核对要点 |
| --- | --- | --- | --- |
| 科研问题与插件价值 | 30 | **真实困难（15）**：原始材料说明成员共同研究什么、配合在哪一步出问题及对研究的影响。<br>**开发理由（15）**：结合原有共享工具、脚本或 Skill，说明哪项协作操作值得接入 DSH。 | 明确分工角色、交接断点与原有痛点（如逐行对表、截图描述裁剪位置）；说明文件交接或共享服务接入的架构选型依据。 |
| 插件解决问题的能力 | 30 | **新增能力（15）**：一方留下的材料、证据或方法，另一方能通过插件接着使用、核对或补充。<br>**结果可靠（15）**：共同产物与各自贡献可核对；换一份适用材料或修订一次仍能走通。 | `init-handoff -> merge-reviews -> adjudicate` 保证条目 100% 守恒、贡献者归属清晰、`revision` 单调递增且可复跑。 |
| 真实使用与科研收益 | 40 | **实际使用（20）**：至少一位实际合作者使用插件完成自己那一步的记录或产物。<br>**实际改善（20）**：对照原协作过程，可核实减少追问、返工或错用；计入整理、核对与维护成本后收益仍成立。 | 必须附脱敏批注、修订记录或共同产物佐证；评估净收益时必须扣除整理、核对与维护成本。 |

## 2. 不可逾越的诚实红线

1. **模拟协作零分红线**：
   - 官方规则明确规定：**如果协作全由作者模拟，「真实使用与科研收益」得 0 分**。
   - 凡仅使用合成演示数据时，必须声明 `evidence_level: "synthetic_demo"`、`claimed_real_collaborator: false` 且 `rubric_assessment.real_usage_and_benefit: 0`。
   - 严禁将 `synthetic_demo` 伪装为 `real_collaborator` 或虚报正分（审计器将触发硬错误 `simulated_collaboration_misrepresentation`）。
2. **外部服务鉴权与离线诚实降级**：
   - 严禁在源码、配置或样例中硬编码 API Key、Token、Webhook Secret 或密码（触发 `hardcoded_secret_detected`）。
   - 当处于离线环境或缺少外部服务环境变量时，必须诚实降级为 `offline_file_handoff` 或 `blocked_missing_credential` 且 `synced: false`，严禁伪造 `synced: true`、`api_called: true` 或 `http_status: 200`（触发 `fabricated_external_sync`）。
3. **条目守恒与修订不可篡改**：
   - 合并与裁决阶段不得静默丢弃输入条目或重复条目 ID（触发 `item_conservation_violation` / `duplicate_item_id`）。
   - 存在分歧的条目不得被静默标为 `unanimous`（触发 `mislabeled_unanimous_conflict`）；标为 `resolved` 的条目必须包含非空 `final_decision` 与 `resolution_rationale`（触发 `invalid_conflict_resolution`）。
   - `revision_history` 版本号必须严格单调递增且与顶层 `revision` 一致（触发 `revision_monotonicity_violation`）。

## 3. 审计 CLI 行为契约（非阻塞默认 + 契约友好）

- **退出码策略**：`collab_audit.py` 默认返回 `0` 并输出包含 `ok`、`status`、`errors`、`warnings`、`summary` 的结构化 JSON；传入 `--strict` 且 `errors` 非空时返回 `1`。
- **原生 `output_contract` 兼容**：
  - 支持 `/input/...`、`/app/...` 绝对路径及相对 POSIX 路径。
  - `sources[]` 与 `uncertainties[]` 同时兼容纯字符串列表与对象列表。
  - 仅在来源对象显式声明 `sha256` 字段时校验 64 位十六进制摘要；省略 `sha256` 不会误报错。
- **交付包卫生**：交付目录仅允许 UTF-8 纯文本安全扩展名（`.md`, `.py`, `.json`, `.jsonl`, `.txt`, `.csv`, `.sql`, `.yaml`, `.yml`, `.sh`），严禁包含符号链接、`__pycache__`、二进制文件或 `GITHUB_URL.txt`。
