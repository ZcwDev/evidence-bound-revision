# RICH-T01 契约夹具（表格 / 批注 / 脚注）

这是合成契约夹具，用来覆盖 `DEV-J01` 没有触及的 DOCX 分支：

- `w:tbl` 表格单元格与黄色 `w:shd`；
- `word/comments.xml` 原生批注；
- `word/footnotes.xml` 脚注；
- 同段序数分组；
- 重复锚点消歧。

它不是模型运行，也不是官方案例、官方 P01 或平台 A/B 证据。`result_fixture.json` 是适配后的契约输出，用于验证提取器与核验器，不用于声称判断质量。

## 文件

| 文件 | 用途 |
| --- | --- |
| `manuscript.docx` | 合成 DOCX，含正文、表格、批注、脚注 |
| `input.json` | 4 个候选，其中 T01-2 为同段序数分组 |
| `extracted.json` | 提取器输出 |
| `result_fixture.json` | 适配后的契约输出 |
| `verify_fixture.json` | 核验报告：`passed=true`，0 error，1 个重复锚点提示 |
| `run_record_fixture.json` | 输入/输出哈希、覆盖范围、夹具来源 |

## 复现

```bash
python3 ../../scripts/extract_docx_judgment.py \
  --input input.json --output extracted.json

python3 ../../scripts/verify_judgment_output.py \
  --output result_fixture.json --input input.json --extracted extracted.json
```

## 结果

核验通过，0 error。T01-4 的 `显著改善` 在正文多处出现，核验器给出“竞争出现位置”提示；输出用 `paragraph_anchor` 和 P5 上下文消歧，没有盲取第一次命中。

夹具改编自 R4 测试套件的 `build_rich_docx` / `build_valid_output`，只用于覆盖读取分支；不把测试夹具冒充真实模型输出。
