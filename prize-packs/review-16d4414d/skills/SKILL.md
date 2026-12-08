---
name: logic-argument-review
description: Audit scientific manuscripts for logical fallacies, causal overclaims, broken argument chains, cross-section contradictions, quantitative statistical inconsistencies, and unsupported claims with verbatim quotes, fine-grained locators, false-positive guardrails, calibrated severity, structured verdicts, and drop-in sentence-level revisions.
---

# 论文逻辑与论证审查（Logic & Argument Review）

以 `/input/case.json`、`task.md` 及实际提供的原稿/附件为唯一事实依据，绝不凭领域先验或记忆补造数据、引文或缺失章节。先读取 `case_id` 与原生 `output_contract`（最终 `/app/output/result.json` 必须原样保留原生字段与路径约定；原生只有 `task_id` 时以其值写入 `case_id` 并同步保留 `task_id`，用 `case_id_source` 注明来源，绝不另造 ID），清点全文结构与完整性；中间产物写入 `/app/work`，最终交付写入 `/app/output`。PDF 优先用 `pdftotext -layout` 提取带换页符 `\f` 的 UTF-8 文本；若遇扫描版无文本、超长截断、附录/引用缺失，必须显式记录覆盖缺口并标注 `status: "partial"` 与 `needs_review`，严禁宣称完成全文审查。

## 1. 五步论证链审查与防误报红线

1. **主张抽取与归属分层（防误报核心）**：通读摘要、引言、方法、结果、讨论与结论，逐条抽取核心主张及其限定条件，强制标注归属并记录显式非缺陷排除项（`FP-*` 写入 `excluded_non_flaws`）：
   - `author_claim`（作者自有主张，核心审查对象）、`cited_prior_work`（转述/引用他人观点）、`hypothetical_or_limitation`（明确假设/局限/谨慎限定）、`intentional_control`（有意设置的对照/阴性对照/消融基准）。
   - **防误报铁律**：严禁把他人观点、明确限定/假设或有意对照误判为作者自相矛盾或过度推断；若原句已使用明确非因果限定（如 "associated with" / "does not establish causation"），不得误报为因果越界。
2. **显式论证链映射（Argument-Chain Mapping）**：对每条核心 `author_claim` 建立 `premise（前提） -> evidence/method（证据与方法） -> warrant/inference（推理桥梁与隐含假设） -> conclusion（结论强度）` 映射表，逐环核查方法是否能回答研究问题、前提是否成立、推理是否跳跃。
3. **精准问题分型与定量统计复核（Precision Categorization & Stat Re-Verification）**：
   - **严格区分 `category`**：`factual_error`（可验证的经验/数值错误）、`logical_fallacy` / `causal_overclaim`（相关推因果、循环论证、非推论 `non_sequitur`、仓促推广 `hasty_generalization`）、`statistical_error`（检验方法/p值/多重检验/分母错误）、`internal_contradiction`（跨章节双侧引文冲突）、`insufficient_evidence`（缺对照/消融/补充材料或引文证据不足），以及 `reporting_norm` / `suggestion`。**`factual_error` 仅限可被原文或算术直接证伪的数值/事实陈述；推理结构无效归 `logical_fallacy`/`causal_overclaim`，证据缺失归 `insufficient_evidence`；严禁将因果越界或逻辑谬误笼统归类为 `factual_error`**。
   - **细分 `flaw_type`**：因果与外推（`correlation_as_causation`、`overgeneralization`、`scope_drift`）；推理与设计（`circular_reasoning`、`non_sequitur`、`hasty_generalization`、`cherry_picking`、`missing_baseline_control_ablation`、`hidden_assumption`、`unaddressed_alternative_hypothesis`、`unsupported_citation`）；统计错误（`p_gt_005_as_no_effect`、`base_rate_neglect`、`multiple_testing_blindness`、`statistical_misinterpretation`、`p_value_recomputation_mismatch`、`sample_size_inconsistency`）；内部矛盾（`cross_section_contradiction`、`text_table_figure_mismatch`、`unfulfilled_promise`）。
   - **确定性定量复核**：对文内报告的相关系数与样本量复算 `t = r * sqrt((n-2)/(1-r^2))` 校验 p 值自洽性；核对摘要/方法/图表/正文的样本量与分组加和守恒；当报告 `m >= 3` 次检验时核算 FWER 与 Bonferroni / BH-FDR 多重检验校正（BH-FDR 的 q 仅在全部 m 个 p 值都已公布时才是精确值；若只知道最小 p 与其余 p 的不等式，必须标注为上界，如 `q <= 0.912`，不得写成精确值）；并校准效应量与 p 值的实质意义（防大样本微效应夸大或低功效无效应误判）。
4. **逐字摘录、细粒度定位、三轴严重度与结构化总评**：
   - 每条问题必须附**原稿逐字摘录**（`verbatim_quote`）与**精确坐标**（Section+Paragraph+Line / 页码 / 图表编号，严禁仅给章节名或 `全文`/`general`）；跨章节矛盾必须成对提供 `conflicting_locator` 与 `conflicting_quote`。
   - 四档严重度（`fatal`/`critical`、`major`、`minor`、`suggestion`）须给出三轴依据（`affects_main_conclusion`、`fixability`、`affects_reproducibility`），避免全标同一级别；覆盖事实核验、引用支持、方法设计、统计报告、论证链、学术规范六类审查面（详见 `references/rubric_and_taxonomy.md`）。
   - `result.json` 的 `overall_verdict` 默认输出**结构化对象**：`{"decision": "accept"|"minor_revision"|"major_revision"|"reject", "confidence": "high"|"medium"|"low", "rationale": "…", "severity_summary": {"fatal": 0, …}, "decisive_findings": ["F-01", ...], "conditions_for_reconsideration": [...]}`（与 `fatal`/`critical`/`major` 数量严格自洽）。若原生 `output_contract` 把该字段钉为字符串或枚举，则契约字段保留字符串，完整对象并列写入 `overall_verdict_detail`，绝不破坏契约；脚本对两种形态都校验。最终 `result.json` 与报告必须自包含：分类理由内联成一句可独立核验的说明（如“correlation_as_causation 属于 causal_overclaim，不是可被原文/算术直接证伪的 factual_error”），不得引用 `references/` 或其他评审包外文件；`facet_coverage` 声明的论证链范围必须与 `argument_map` 实际链数一致（6 条即 AC-01–AC-06）。
5. **落到具体句子的可替换修改建议**：每条问题必须给出可执行的 `revision_guidance`（指明补什么证据/对照、改哪一句、结论降级到何种限定强度，并提供可直接替换的改写句），严禁“建议补充论证”“建议加强逻辑”等空泛套话。

## 2. 确定性审计脚本（默认非阻塞，兼容原生契约）

```bash
# 1. 盘点原稿与附件、计算 SHA-256、提取章节行号并检测截断/空扫描风险
python3 /skills/weekly-skill/scripts/logic_review_audit.py inventory \
  --root /app/work/materials --output /app/output/inventory.json

# 2. 定量统计自洽复核（r/n/p 校验、分组样本守恒、m>=3 Bonferroni/BH-FDR、效应量-p值校准）
python3 /skills/weekly-skill/scripts/logic_review_audit.py verify-stats \
  --checks /app/work/statistical_checks.json --output /app/output/stats-audit.json

# 3. 校验论证链与问题清单：逐字摘录、细定位、分类防误归、防误报、三轴严重度与总评自洽
python3 /skills/weekly-skill/scripts/logic_review_audit.py verify-review \
  --review /app/work/argument_map.json --manuscript /app/work/materials/manuscript.txt \
  --output /app/output/review-audit.json

# 4. 校验最终 result.json（兼容 /input/... 与 /app/... 路径、结构化或字符串 overall_verdict，并核对原生契约字段）
python3 /skills/weekly-skill/scripts/logic_review_audit.py verify-result \
  --result /app/output/result.json --manuscript /app/work/materials/manuscript.txt \
  --case /input/case.json --output-dir /app/output --output /app/output/result-audit.json
```

上述命令**默认退出码 `0`（非阻塞）**，但会在 `errors` 中硬标记真实审查失真（无摘录/粗定位、摘录或数字在原文不存在、把逻辑/因果谬误误归为 `factual_error`、误报他人观点或明确限定、空泛建议、严重度与总评自相矛盾、定量统计自洽冲突、截断却宣称全文审完）。落盘前须清空全部 `errors`；CI/单测可加 `--strict` 启用非零退出码。

## 3. 异常处理与能力边界

- 若补充材料、引用原文、独立数据表缺失或稿件被截断/无法解析，将受影响条目记为 `needs_review`、标注 `status: "partial"` 并在 `uncertainties` 中说明缺失内容与复核前提，绝不凭空下结论；尽早落盘诚实的阶段性 `/app/output/result.json`。引用原文不可得时只评转引措辞与归属（如 Smith 类引文边界），不断言 `unsupported_citation`。
- 本 Skill 聚焦论文论点、证据、推理链、文内统计自洽与跨章节一致性审查，不负责文字润色、查重/学术不端判定、参考文献格式排版、原始微数据重跑或投稿选刊；完整分类表与示例见 `references/rubric_and_taxonomy.md`、`README.md` 与 `example/`。
