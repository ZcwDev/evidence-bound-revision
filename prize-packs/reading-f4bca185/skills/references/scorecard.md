# 自查评分表与交付前核验清单（Scorecard — R8）

本清单对应任务书五个评分维度与科研深度阅读核心要求，供 Agent 在写入最终 `/app/output/result.json` 前逐项自查。

## 1. 实际效果（40 分）
- [ ] **契约与任务完成度**：严格遵守 `/input/case.json` 与 `output_contract`（含 `case_id`），端到端产出可统计数据表/深度阅读回答、`changes`、`conflicts` 与 `issues`/`uncertainties`。
- [ ] **多层次科学综合**：涵盖研究问题与设计、实验设置/样本量/分母/对照基线、精确量化发现（含单位与误差/CI/p 值）、作者自述 vs 未明示方法学局限、跨文献对比与冲突说明。
- [ ] **结果正确性**：十进制精确换算无浮点漂移，无 `%`/fraction 或单位量纲漂移；真实 `0` 保留，缺失项保持 `null`/空缺绝不插补。
- [ ] **结果可核验性**：`scripts/reading_audit.py verify-citations` 返回码 `0`，每条关键结论具备真实源文件、具体定位（页码/章节/段落/图表/行号）与可核对的逐字引文/数值。
- [ ] **表示层契约（r8）**：`value` 为原生 JSON 数字且 `raw_value` 保留原串；locator 结构化；`quote` 是连续逐字子串（表格/JSON 引单行，跨行用 `quote_lines` + `json_path` 并标 `quote_is_contiguous: false`）；推断单位带 `unit_inferred`/`unit_basis`；缺失附件 `file`/`path` 为 `null` 且有 `label`/`declared_in`/`missing_status`。

## 2. 使用增益（25 分）
- [ ] **规则可配置且契约友好**：别名、换算系数、值域与缺失记号均通过外部 `rules.json` 配置；核验脚本兼容原生 `output_contract` 与 `normalize.py` 输出，不引入无效 schema 重试开销。
- [ ] **真实阅读错误拦截**：自动捕获伪造引文、缺失定位、无依据数值、单位/量纲漂移、静默吞并冲突、缺值插补与虚假 `complete` 状态，并提示因果过度外推、跨源串味与缺失基线对比。

## 3. 创新增益（15 分）
- [ ] **分母与条件边界清晰**：按 `(subject, measure, context, denominator, unit)` 区分不同实验条件、重复记录（`duplicates`）与真实冲突（`conflicts`）；更正公告保留 `superseded` 溯源链。
- [ ] **局限性与缺失语义细分**：区分作者自述局限与未明示方法学局限，区分 `not_detected` / `below_lod` / `below_loq` / `not_reported` / `not_applicable` / `pending_clarification`。

## 4. 可靠体验（10 分）
- [ ] **幂等与行守恒**：重复运行结果一致，且 `input_count == len(normalized) + len(duplicates) + len(issues)`。
- [ ] **诚实降级**：只要存在不可读材料、未映射字段、未知单位或未解冲突，`status` 必须为 `partial` 或 `insufficient_evidence` 并在 `uncertainties` 中说明人工复核位置。

## 5. 生态贡献（10 分）
- [ ] **文档与示例齐全**：`SKILL.md`、`README.md`、`references/scorecard.md`、`example/` 路径一致、可复现，且明确标注 `example/` 仅为接口演示。
