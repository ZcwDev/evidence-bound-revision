# 最小可运行示例（仅作接口演示）

> **声明**：本目录所有文件均为**最小接口示例（Illustrative Example Only）**，用于展示 `normalize.py` 与 `scripts/reading_audit.py` 的输入输出契约和调用方式，**不是**正式评测案例，也不是预先生成的正式答案。

## 运行命令

在提交包根目录执行：

```bash
# 1. 运行精确十进制标准化
python3 normalize.py example/sample_input.json /tmp/example_cleaned.json --rules example/sample_rules.json

# 2. 对示例结果运行三项证据与契约核验
python3 scripts/reading_audit.py verify-citations --result example/sample_result.json --sources-dir example/sources
python3 scripts/reading_audit.py check-conflicts --claims example/sample_result.json
python3 scripts/reading_audit.py verify-result --result example/sample_result.json
```

预期结果：上述 4 条命令均返回退出码 `0`。
