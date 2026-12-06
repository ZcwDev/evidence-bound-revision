# Synthetic Example (NOT an Official Evaluation Case, R2)

本目录为**完全合成的最小调用示例**，仅用于演示 `citation-fact-verification`（R2）Skill 的结构化双坐标定位、零编造缺失路径约束、SHA-256 来源清单与全字段结构化不确定性校验流程，不代表任何正式评测案例或真实论文数据。

## 文件说明

- `manuscript.txt`：合成原稿摘录（带 `[Page 4]` / `[Page 5]` 印刷页标），用于演示印刷页行与本地文件行号的分离定位。
- `references/ref_chen2023.txt`：合成参考文献 1（完整支持论断 1，仅部分支持论断 3）。
- `references/ref_patel2022.txt`：合成参考文献 2（在方向与数值上直接反驳论断 2）。
- `expected_refs.json`：预期参考文献列表（含 1 篇缺失文献 `unavailable2024`，其 `path` 为 `null`）。
- `checks.json`：合成论断-引文核查结果（使用结构化双坐标定位对象；`CHK-04` 因文献缺失，`source_file` 与 `source_locator` 均为 `null`）。
- `result.json`：合成最终交付结果（所有可用来源含实测 64-hex `sha256`，缺失来源 `path: null`，`status: "partial"` 并附全字段 `uncertainties`）。

## 运行命令

```bash
python3 ../scripts/fact_verify_audit.py inventory --root . --expected-refs expected_refs.json
python3 ../scripts/fact_verify_audit.py verify-checks --checks checks.json --root .
python3 ../scripts/fact_verify_audit.py verify-result --result result.json --root .
```
