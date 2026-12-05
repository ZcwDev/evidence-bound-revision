# 自查评分表与交付前核验清单（Scorecard）

本清单对应任务书五个评分维度，供 Agent 或用户在生成最终 `/app/output/result.json` 前逐项自检。

## 1. 实际效果（40 分）
- [ ] **任务完成度**：端到端产出可统计的干净数据表、行级变更记录（`changes`）、冲突清单（`conflicts`）与待确认清单（`issues` / `uncertainties`）。
- [ ] **结果正确性**：十进制精确换算无浮点漂移；缺值处保持空缺或进入 `issues`，绝不编造。
- [ ] **结果完整性**：覆盖字段规范、单位换算、同义词归一、缺失与异常、重复记录、来源与变更记录六大要素。
- [ ] **结果可核验性**：`scripts/reading_audit.py verify-citations` 通过（返回码 0），每条关键结论具备有效来源文件、页码/章节/段落/表定位、逐字引文及可追溯数值。

## 2. 使用增益（25 分）
- [ ] **规则可配置**：新增字段别名、单位系数与缺失记号通过外部 `rules.json` 声明，无需修改代码。
- [ ] **自动化核验**：通过 `verify-citations` / `check-conflicts` / `verify-result` 自动拦截伪造引文、漏标定位、静默吞并冲突与虚假 `complete` 状态。

## 3. 创新增益（15 分）
- [ ] **保守归并边界**：明确区分“完全重复记录（`duplicates`）”与“同身份数值冲突（`conflicts`）”以及“不同实验条件（不同 `context`）”。
- [ ] **诚实状态闸门**：只要存在不可读材料或未解冲突/异常，强制降级为 `partial` 或 `insufficient_evidence` 并公开 `uncertainties`。

## 4. 可靠体验（10 分）
- [ ] **幂等与守恒**：同一输入重复运行结果一致，且满足 `input_count == len(normalized) + len(duplicates) + len(issues)`。
- [ ] **异常容错**：未知单位、未声明区域格式、缺省上下文、损坏/缺失源文件均被捕获并结构化报告，不崩溃或静默丢行。

## 5. 生态贡献（10 分）
- [ ] **文档与示例齐全**：`SKILL.md`、`README.md`、`references/scorecard.md`、`example/` 路径与命令一致且全部可独立复现。
- [ ] **示例边界清晰**：`example/` 明确标注为接口示例，不冒充正式评测案例或预制答案。
