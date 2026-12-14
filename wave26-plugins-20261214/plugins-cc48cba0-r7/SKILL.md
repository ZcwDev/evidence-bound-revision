---
name: dsh-research-plugin-workbench
description: Build, execute, and audit DeepSeek Harness (DSH) scientific research plugins—including deterministic CSV numeric claim provenance checks, package hygiene, and honest rubric-aligned verification.
---

# DSH 科研插件开发与溯源校验（DSH Research Plugin Workbench）

面向 DeepSeek Harness（DSH）科研插件赛题，以真实课题材料、插件源码与实际运行记录为唯一事实依据，绝不凭空编造 DSH 运行输出、模型调用记录或科研使用证据。核心工作流分为“定量溯源核验 + 插件包交付审计 + 诚实分级汇报”三阶段。

## 1. 核心科研能力：CSV 定量论断溯源校验

针对综述、汇报或论文写作中“引用数值需反复翻原表、易混行或混单位”的真实困难，使用内置确定性脚本 `scripts/check_claims.py` 将报告中的结构化数值声明与原始 CSV 精确对齐：

1. **唯一定位与原表哈希**：为每条声明设置 `where` 字段唯一锁定源表行，记录文件 SHA-256 与 `record_end_line`，缺行（`missing_row`）或歧义行（`ambiguous_row`）立即阻断。
2. **严格单位隔离与显式换算**：区分 `source_unit` 与 `declared_unit`，绝不静默推断或换算单位。直接读数仅接受相等单位或显式 `convert_from`（支持 Pa/kPa/MPa 与 V/mV 同量纲换算）；源单位缺失时标为 `numeric_match_unit_unverified` 并返回非零。
3. **派生相对误差归一**：`observed` / `reference` 相对误差（`unit: "%"`）须先核验双操作数源单位（共享 `unit_column` 或分列 `operand_unit_columns`）及 `common_unit`，保留原值、归一值与换算依据；分母为零或缺源单位时拒绝通过。

```bash
python3 scripts/check_claims.py <source.csv> <claims.json> <claim-report.json>
```

## 2. DSH 插件交付与三项确定性门禁（Python 3.9+ 标准库）

交付插件前须覆盖官方三项交付物（完整 DSH 插件文件、脱敏样例与实际产物、含 DSH 版本/安装配置/启动入口/样例复核/复用说明的 `README.md`），并依次执行三项确定性门禁（均须退出码 `0`）：

```bash
# 1. 清点插件工作区：仅允许 UTF-8 文本扩展名，禁止符号链接，计算相对路径 SHA-256
python3 scripts/plugin_audit.py inventory \
  --root <plugin_root> --expected-artifacts <expected.json> \
  --output <inventory.json>

# 2. 校验插件包与运行证据：核验 SKILL.md 前置元数据、README 交付要素、
#    check_claims 报告与源 CSV 的 SHA-256 一致性，拦截伪造工具输出与“样例冒充真实科研使用”
python3 scripts/plugin_audit.py verify-plugin \
  --manifest <plugin-manifest.json> --root <plugin_root> \
  --output <plugin-audit.json>

# 3. 校验最终 result.json：强制相对路径 SHA-256 来源、结构化分型 uncertainties、
#    零伪造工具输出，以及外部凭据/真实使用缺失时的 partial/insufficient_evidence 门禁
python3 scripts/plugin_audit.py verify-result \
  --result <result.json> --root <plugin_root> \
  --output <result-audit.json>
```

## 3. 评分校准、异常处理与诚实边界

- **严格区分演示样例与真实科研使用**：依据评分标准（详见 `references/scorecard.md`），若仅有合成/演示样例而缺少本人在研究中实际使用的非合成产物，必须将 `usage_evidence_level` 标为 `demo_only` 或 `missing`，并在 `rubric_assessment.real_usage_and_benefit` 如实计 `0` 分，严禁以样例冒充真实科研收益。
- **外部环境与凭据不可用时的诚实降级**：当离线环境缺少 DSH 运行时、模型 API 凭据（如 `MISSING_CREDENTIAL`）或外部服务不可达时，对应 `tool_runs` 须标为 `blocked_missing_credential` 或 `blocked_unavailable`，严禁填写 `exit_code: 0`、`model_invoked: true` 或编造输出摘要。
- **结构化不确定性与状态门禁**：凡存在凭据缺失、DSH 运行时不可用、真实使用证据缺失或外部服务不可达，最终 `result.json` 的 `status` 必须为 `partial` 或 `insufficient_evidence`（不得标为 `completed`），并在 `uncertainties` 中以 `{type, description, affected_items}` 结构化记录。
- **源数据只读与路径可移植性**：校验过程严禁修改原始 CSV 或历史实验产物；所有来源与输出引用均采用相对路径并附 64 位十六进制 SHA-256 摘要，禁止绝对路径或父目录穿越（`..`）。
- **包内卫生规范**：交付包仅包含 UTF-8 文本文件（`.md` / `.py` / `.json` / `.jsonl` / `.txt` / `.csv`），不包含符号链接或未经授权的外部数据外传。
- **最小可执行样例**：参见 `example/`（全部明确标注为合成样例）与 `README.md`。
- **评分细则与不确定性词表**：参见 `references/scorecard.md`。
