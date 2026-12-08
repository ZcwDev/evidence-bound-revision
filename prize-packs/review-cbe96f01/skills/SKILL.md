---
name: citation-fact-verification
description: Verify scientific claims against cited sources via atomic claim decomposition, subtle distortion detection, dual-locator verbatim quotes, missing-source path=null anti-fabrication, quote-grounded replacement wording, and a contract-friendly audit CLI.
---

# 引用与事实核验（Citation & Fact Verification）

以 `/input/case.json`、`task.md`、原稿及实际提供的参考文献为唯一事实依据，绝不凭记忆或领域标签补造引文与数据。先读取 `case_id` 与原生 `output_contract`（最终 `/app/output/result.json` 必须原样保留原生字段与路径约定），清点原稿与可用文献；中间文件写入 `/app/work`，最终交付写入 `/app/output`。PDF 优先用 `pdftotext -layout` 提取带换页符 `\f` 的 UTF-8 文本。

## 1. 核验流程与六类审查面

1. **材料清点与零编造路径红线**：清点原稿与全部可获取参考文献，记录真实路径与 64 位小写十六进制 SHA-256。若参考文献不在输入快照中，`path`/`source_file` **必须为 `null`**，**严禁编造或推测不存在的文件名、引文摘录或定位**。同步核查来源等级、预印本/正式版差异及更正/撤稿线索。
2. **原子化论断拆解（Atomic Claim Decomposition）**：遇到复合句或多重引用句时，拆解为可独立核验的原子子论断（`sub_claims`），逐一核对五个维度：
   - `numerical_value`（精确数值、样本量 `n`、单位、四舍五入、SD/CI）
   - `direction_effect_size`（正负号、上升/下降方向、效应量、相对风险 vs 绝对风险）
   - `statistical_significance`（`p` 值、置信区间是否跨零、多重比较/事后分析限定）
   - `population_scope`（体外/动物 vs 临床人群、亚组 vs 总体、剂量/条件/周期）
   - `citation_attribution`（作者/年份/图表归属、一手原文 vs 二次转引链）
3. **双坐标定位与词元边界逐字摘录**：每条可核验子论断提供双源逐字摘录（不截断数字、正负号与单位）及结构化双坐标定位 `{document_page, document_line, file_line}` 或 `{section, page, line, file_line}`，严禁将印刷页码与纯文本第 1 页行号混用或使用 `general`/`全文` 等笼统定位。
4. **五档支持判定与细微失真分型（`verdict` + `distortion_type`）**：
   - `supported`：引文原文完整支持核心事实、数值、方向、显著性与适用范围。
   - `partially_supported`：存在细微失真，须标明 `distortion_type`：`overgeneralized_scope`（范围过度外推）、`subgroup_as_overall`（以亚组代总体）、`relative_vs_absolute_risk`（混淆相对/绝对风险）、`omitted_qualifier`（省略关键限定）、`correlation_as_causation`（相关推因果）、`secondary_citation_drift`（二次转引漂移）。
   - `contradicted`：与原文直接冲突：`reversed_direction_sign`（方向/正负号颠倒）、`wrong_number_or_unit`（数值/单位错误）、`opposite_conclusion`（结论相反）、`significance_inversion`（显著性颠倒）、`internal_numeric_inconsistency`（摘要/正文/图表自相矛盾）。
   - `misattributed_citation`：引用张冠李戴：`wrong_paper_cited`、`claim_absent_from_source`、`wrong_author_year_or_figure`。
   - `unverifiable_source_unavailable`：全文缺失、仅摘要不足或不可解析；`path`/`source_file` 必须为 `null`，严禁给出前四档判定或编造引文内容。
5. **基于原文摘录的可操作改写与六面覆盖**：所有非 `supported` 条目均须附信号类型（`factual_error`/`insufficient_evidence`/`reporting_norm`/`suggestion`）、严重度（`critical`/`major`/`minor`/`suggestion`）、`revision_guidance` 与**紧扣已核验 `source_quote` 的精准替换表述 `replacement_text`**（缺失文献则给保守限定与补核步骤）。全稿覆盖事实核验、引用支持、方法设计、统计报告、论证链、学术规范六类审查面（详见 `references/scorecard.md`）。

## 2. 确定性审计工具（默认非阻塞，兼容原生契约）

```bash
# 1. 清点原稿与文献，计算 SHA-256；缺失文献显式输出 path: null
python3 /skills/weekly-skill/scripts/fact_verify_audit.py inventory \
  --root /app/work/materials --expected-refs /app/work/expected_refs.json \
  --output /app/output/inventory.json

# 2. 校验双源逐字摘录、原子子论断、数值/方向/显著性一致性与缺失来源零编造
python3 /skills/weekly-skill/scripts/fact_verify_audit.py verify-checks \
  --checks /app/work/checks.json --root /app/work/materials \
  --output /app/output/checks-audit.json

# 3. 校验 result.json（兼容 /input/... 路径及字符串或对象形态的 sources/uncertainties）
python3 /skills/weekly-skill/scripts/fact_verify_audit.py verify-result \
  --result /app/output/result.json --root /app/work/materials \
  --output /app/output/result-audit.json
```

上述命令**默认非阻塞（退出码 `0`）**，不会因原生 `output_contract` 字段形态（如 `/input/...` 路径、纯字符串 `sources`/`uncertainties`）卡死流程；但会清晰分离 `errors` 与 `warnings`。落盘前务必修复全部 `errors`（编造摘录、**摘录不在所写行号**、缺失文献编造路径、`supported` 判定与数值/方向/显著性证据矛盾——含小数数值不一致、SHA-256 不一致）；如需硬门禁可加 `--strict`。

v2 新增两条硬规则，对应本期评测对同类作品的点评「页码写明是期刊页还是文件页，用户按页码翻不到原句」与「附注提醒和主结论打架」：① `source_quote` 必须在 `source_locator.file_line` 所指的行里找到，否则报 `*_quote_not_at_stated_file_line`；② `supported` 判定下，原稿小数与引文小数无一匹配（按原稿显示精度取容差）即报 `decimal_mismatch`。

**真实文献示例**：`example/case-real-01/` 用一篇真实开放获取论文（Abraham et al. 2021, *Cureus*, PMCID PMC8712214, CC BY）核验一篇学生摘录的 7 条论断：3 条支持、2 条部分支持（比值比被写成「人数翻四倍」；范围外推到所有医学专业）、1 条数值矛盾（27.92 对 17.92）、1 条张冠李戴（原文没有的六个月随访）。`faults.json` 登记了每处刻意写入的错误；`demo/run_demo.sh` 另用五种篡改验证审计确实会拒绝。

## 3. 异常处理与交付边界

- 任意参考文献缺失或不可解析时，对应条目设 `unverifiable_source_unavailable` 且 `path`/`source_file` 为 `null`，`result.json` 如实标注 `status: "partial"`（或原生契约等价状态）并在 `uncertainties` 写明影响条目与解除阻塞所需材料。
- 无法在线核查撤稿或版本差异时如实记录不确定性；尽早落盘诚实的阶段性 `/app/output/result.json`（完整保留原 `output_contract` 字段与 `case_id`），并保留审计日志供复核。
- 本 Skill 聚焦引用支持、事实核验、双坐标定位、数值一致与学术规范审查，不负责论文润色、综述写作或替代数据分析；示例见 `example/` 与 `README.md`。
