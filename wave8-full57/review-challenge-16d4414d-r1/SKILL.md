---
name: logic-argument-review
description: Audit scientific manuscripts for logical flaws, broken argument chains, cross-section contradictions, statistical misinterpretations, and unsupported claims with verbatim quotes, fine-grained locators, false-positive guardrails, calibrated severity, and sentence-level revisions.
---

# 论文逻辑与论证审查（Logic & Argument Review）

以 `/input/case.json`、`task.md` 及实际提供的原稿/附件为唯一事实依据，绝不凭领域先验或记忆补造数据、引文或缺失章节。先读取 `case_id` 与原生 `output_contract`（最终 `/app/output/result.json` 必须原样保留原生字段与路径约定），清点全文结构与完整性；中间产物写入 `/app/work`，最终交付写入 `/app/output`。PDF 优先用 `pdftotext -layout` 提取带换页符 `\f` 的 UTF-8 文本；若遇扫描版无文本、超长截断、附录/引用缺失，必须显式记录覆盖缺口并标注 `status: "partial"` 与 `needs_review`，严禁宣称完成全文审查。

## 1. 五步论证链审查与防误报红线

1. **主张抽取与归属分层（防误报核心）**：通读摘要、引言、方法、结果、讨论与结论，逐条抽取核心主张及其限定条件，并强制标注归属类别：
   - `author_claim`（作者自有主张，核心审查对象）
   - `cited_prior_work`（转述/引用他人观点）
   - `hypothetical_or_limitation`（作者明确标注的假设情形、局限性或谨慎限定）
   - `intentional_control`（有意设置的对照组、阴性对照或消融基准）
   - **防误报铁律**：严禁把他人观点、明确限定/假设或有意对照误判为作者自相矛盾或过度推断；若原句已使用明确非因果限定（如 "associated with" / "does not establish causation"），不得误报为因果越界。
2. **显式论证链映射（Argument-Chain Mapping）**：对每条核心 `author_claim` 建立 `premise（前提） -> evidence/method（证据与方法） -> warrant/inference（推理桥梁与隐含假设） -> conclusion（结论强度）` 映射表，逐环核查方法是否能回答研究问题、前提是否成立、推理是否跳跃。
3. **逻辑与科学谬误精准分型（Taxonomy）**：逐项排查并标注具体 `flaw_type`：
   - **因果与外推**：`correlation_as_causation`（相关/观察性设计推因果）、`overgeneralization`（结论超出所测人群/物种/模型/样本/条件范围）、`scope_drift`（限定条件在讨论/结论中悄悄消失）。
   - **推理与设计漏洞**：`circular_reasoning`（循环论证/窃取论题）、`cherry_picking`（选择性报告有利指标或子集）、`missing_baseline_control_ablation`（缺少关键基线、对照组或消融实验）、`hidden_assumption`（关键隐含假设未声明或未检验）、`unaddressed_alternative_hypothesis`（未排除显而易见的替代解释/混杂因素）、`unsupported_citation`（所引文献不支持该论断）。
   - **统计误读**：`p_gt_005_as_no_effect`（将 `p > 0.05` 误读为“证明无效应/等价”）、`base_rate_neglect`（忽略基率/先验概率）、`multiple_testing_blindness`（多重检验未校正或事后亚组当作预先假设）、`statistical_misinterpretation`（混淆效应量与显著性、相对与绝对风险、置信区间解读错误）。
   - **跨章节内部矛盾**：`cross_section_contradiction`（摘要/引言/方法/结果/讨论/结论前后冲突）、`text_table_figure_mismatch`（正文数值/方向/趋势与图表不一致）、`unfulfilled_promise`（引言承诺的研究问题或实验在方法/结果中未交付）。
4. **逐字摘录、细粒度定位与严重度校准**：
   - 每条已确认问题必须附**原稿逐字摘录**（`verbatim_quote`，跨章节矛盾须附双侧摘录）与**精确坐标**（章节+段落/页码/行号/图表编号，严禁仅给章节名或 `全文`/`general`）。
   - 严格区分四类信号（`factual_error` / `insufficient_evidence` / `reporting_norm` / `suggestion`）与四档严重度（`fatal`/`critical` 推翻主结论或致命逻辑断裂、`major` 显著削弱核心论点或可复现性、`minor` 局部表述/口径瑕疵、`suggestion` 改进建议），给出分级依据（`affects_main_conclusion`、`fixability`、`affects_reproducibility`），避免全标同一级别；且总体判定（`overall_verdict`）必须与 `fatal`/`critical`/`major` 数量严格自洽。
   - 全稿覆盖事实核验、引用支持、方法设计、统计报告、论证链、学术规范六类审查面（详见 `references/rubric_and_taxonomy.md`）。
5. **落到具体句子的可执行修改建议**：每条问题必须给出可执行的 `revision_guidance`（写明**补什么证据/对照、改哪一句表述、把哪个结论降级到何种限定强度**，附可落地的改写示例），严禁“建议补充论证”“建议加强逻辑”等空泛套话。

## 2. 确定性审计脚本（默认非阻塞，兼容原生契约）

```bash
# 1. 盘点原稿与附件、计算 SHA-256、提取章节行号并检测截断/空扫描风险
python3 /skills/weekly-skill/scripts/logic_review_audit.py inventory \
  --root /app/work/materials --output /app/output/inventory.json

# 2. 校验论证链与问题清单：逐字摘录匹配、细粒度定位、防误报、严重度与结论自洽、可执行建议
python3 /skills/weekly-skill/scripts/logic_review_audit.py verify-review \
  --review /app/work/argument_map.json --manuscript /app/work/materials/manuscript.txt \
  --output /app/output/review-audit.json

# 3. 校验最终 result.json（兼容 /input/... 与 /app/... 路径及字符串或对象形态的 sources/uncertainties）
python3 /skills/weekly-skill/scripts/logic_review_audit.py verify-result \
  --result /app/output/result.json --manuscript /app/work/materials/manuscript.txt \
  --output /app/output/result-audit.json
```

上述命令**默认退出码 `0`（非阻塞）**，原生 `output_contract` 字段、路径风格或省略 `sha256` 均不会触发假报错；但会在 `errors` 中硬标记真实审查失真（无摘录/粗定位、摘录或数字在原文中不存在、误报他人观点或明确限定为自相矛盾/因果越界、空泛建议、严重度与总评自相矛盾、截断却宣称全文审完）。落盘前须清空全部 `errors`；CI/单测可加 `--strict` 启用非零退出码。

## 3. 异常处理与能力边界

- 若补充材料、引用原文、原始数据表缺失或稿件被截断/无法解析，将受影响条目记为 `needs_review` 并在 `uncertainties` 中说明缺失内容与复核前提，绝不凭空下结论；尽早落盘诚实的阶段性 `/app/output/result.json` 与可复核中间记录。
- 本 Skill 聚焦论文论点、证据、推理链、统计逻辑与跨章节一致性审查，不负责文字润色、查重/学术不端判定、参考文献格式排版、原始数据统计复算或投稿选刊；完整分类表与示例见 `references/rubric_and_taxonomy.md`、`README.md` 与 `example/`。
