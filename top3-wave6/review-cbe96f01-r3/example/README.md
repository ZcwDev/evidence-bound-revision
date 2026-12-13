# Synthetic Example (NOT an Official Evaluation Case, R3)

本目录为**完全合成的最小调用示例**，用于演示 `citation-fact-verification`（R3）Skill 的原子化论断拆解（`sub_claims`）、五档判定与细微失真分型、基于原文摘录的精准替换表述（`replacement_text`）、缺失文献 `path: null` 反编造约束以及默认非阻塞 / `--strict` 审计流程，不代表任何正式评测案例或真实论文数据。

## 文件说明

- `manuscript.txt`：合成原稿摘录（含复合句：同一句中前半句数值正确、后半句过度外推至临床；另含方向数值反转、张冠李戴与缺失文献断言）。
- `references/ref_chen2023.txt`：合成参考文献 1（完整支持 `CHK-01.1` 的数值，反驳/限定 `CHK-01.2` 的临床外推）。
- `references/ref_patel2022.txt`：合成参考文献 2（在方向与数值上反驳 `CHK-02`，并表明 `CHK-03` 属于张冠李戴）。
- `expected_refs.json`：预期参考文献列表（含 1 篇缺失文献 `unavailable2024`，其 `path` 为 `null`）。
- `checks.json`：合成核查记录（展示 `sub_claims` 原子拆解、`distortion_type` 与 `replacement_text`）。
- `result.json`：合成最终交付结果（含实测 64-hex `sha256`、缺失来源 `path: null`、`status: "partial"` 与结构化 `uncertainties`）。

## 运行命令

```bash
python3 /skills/weekly-skill/scripts/fact_verify_audit.py inventory --root example --expected-refs example/expected_refs.json
python3 /skills/weekly-skill/scripts/fact_verify_audit.py verify-checks --checks example/checks.json --root example --strict
python3 /skills/weekly-skill/scripts/fact_verify_audit.py verify-result --result example/result.json --root example --strict
```
