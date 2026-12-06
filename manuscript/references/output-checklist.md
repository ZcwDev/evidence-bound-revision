# 交付前逐项自查清单（Manuscript R7）

1. **输入与范围边界**
   - 已读取 `case.json`、`task.md` 与全部有效材料；未将作废草稿或便条数值带入终稿。
   - 修订类任务中，所有锁定段落、标题及授权外文本已逐字保留。
2. **数值与统计口径**
   - 独立样本量（如独立批次/受试者）未被技术重复膨胀。
   - 均值±标准差（Mean ± SD）、标准误（SE）与中位数（IQR）未混用。
   - 派生统计量由代码从原始数据实算，未心算或编造 P 值/显著性。
   - 摘要、正文、表格与图注中的每项数值与单位三向一致。
3. **引用与声明**
   - 每条文内引用均对应参考文献列表中的真实条目，且语义支撑其所在论断。
   - 无关文献已剔除；原始记录缺失 DOI 时标注「DOI 待核」，不编造 DOI，不将未外部核验的 DOI 称为已独立验证。
   - 未提供的伦理审批号、资助编号、利益冲突或数据仓库链接明确标注「待作者确认」，不写「免除伦理」。
4. **机器可核验溯源**
   - 现场契约要求 `evidence_map` 时，`result.json` 包含全部 `output_contract` 字段及精确 `case_id`，严格 JSON 无 `NaN`/`Infinity`。
   - `evidence_map` 每条均含 `claim_id`、`statement_or_value`、`source_file`、`location`、`verbatim_quote`、`derivation`、`citation_key`。
   - 已运行 `python3 scripts/check_manuscript_consistency.py` 并返回 `passed: true`（0 issues）。若现场契约没有 `evidence_map`，不要为了跑脚本而另造字段；改用人工三向核对并记录限制。
5. **交付文件**
   - 主稿、`result.json`、图表和预览均为最终版本，路径与文件名遵循现场契约。
   - 无法生成的图、预览或统计量明确列入 `uncertainties`，不伪造文件或运行日志。
