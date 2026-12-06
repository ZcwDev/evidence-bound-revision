# 合成示例（Synthetic Example, r3）

> **声明**：本目录中的所有文件均为**最小合成示例**，仅用于演示 `r3` 版本的输入结构、结构化 `source_evidence` 对象、原生批注隔离、重复锚点竞争段落引用与分组归并契约，不包含任何真实评审或固定案例（C01—C03）的原稿、候选清单或标注结果。

- `sample_input.json`：演示 `input.json` 的相对路径、共用指令引用、`candidates` 与 `candidate_groups` 声明方式。
- `sample_output.json`：演示符合 `r3` 契约的 `output.json`（含结构化 `source_evidence` 对象数组、`is_comment: true` + `comment_id` + `author`、竞争段落消歧引文、`common_instructions_log`、`candidate_ledger_check` 与非正文批注隔离护栏）。

可使用校验脚本验证示例结构（无 DOCX 提取时的基础契约自检）：

```bash
python3 ../scripts/verify_judgment_output.py \
  --output sample_output.json \
  --input sample_input.json
```
