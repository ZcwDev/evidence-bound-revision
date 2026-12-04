# 最小示例工单

读取 `main.tex` 和 `review-signoff.md`，把结果段从 stage-1 更新到 stage-2。只修改 `RESULT-BLOCK-BEGIN` 与 `RESULT-BLOCK-END` 之间的一段，保留文档类和结论边界。

实际编译 `main.tex`，交付可编辑源码、PDF、日志和 `result.json`。`result.json` 保留 `case.json` 的 `output_contract` 字段；变化数值按 Skill 第 5 节给出 `source_map`。草稿值不得作为 stage-2 结果。
