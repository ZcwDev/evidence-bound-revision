# Synthetic Example (NOT an Official Evaluation Case)

本目录为**完全合成的最小调用示例**，仅用于演示 `citation-fact-verification` Skill 的输入结构、CLI 核验流程与输出契约，不代表任何正式评测案例或真实论文数据。

## 文件说明

- `manuscript.txt`：合成原稿（2 页，以 `\f` 分页），包含 4 条带引用的论断。
- `references/ref_chen2023.txt`：合成参考文献 1（完整支持论断 1，仅部分支持论断 3）。
- `references/ref_patel2022.txt`：合成参考文献 2（在方向与数值上直接反驳论断 2）。
- `expected_refs.json`：预期参考文献列表（包含 1 篇刻意缺失的 `references/ref_unavailable2024.txt`）。
- `checks.json`：合成论断-引文核查结果（覆盖 `supported`、`contradicted`、`partially_supported`、`unverifiable_source_unavailable`）。
- `result.json`：合成最终交付结果（因存在缺失文献，诚实标为 `status: "partial"` 并附结构化分型 `uncertainties`）。

## 运行命令

```bash
python3 ../scripts/fact_verify_audit.py inventory --root . --expected-refs expected_refs.json
python3 ../scripts/fact_verify_audit.py verify-checks --checks checks.json --root .
python3 ../scripts/fact_verify_audit.py verify-result --result result.json
```
