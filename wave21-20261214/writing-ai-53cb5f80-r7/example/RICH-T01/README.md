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
| `manuscript.docx` | 合成 DOCX，含正文、表格、批注、脚注。原始二进制不随 submission 上传，完整文件在 `judgment/releases/r5-candidate/fixtures/RICH-T01-manuscript.docx` |
| `input.json` | 4 个候选，其中 T01-2 为同段序数分组 |
| `extracted.json` | 提取器输出 |
| `result_fixture.json` | 适配后的契约输出 |
| `verify_fixture.json` | 契约夹具核验报告：`passed=true`，0 error，1 个重复锚点提示 |
| `run_record_fixture.json` | 契约夹具的输入/输出哈希、覆盖范围、来源 |
| `result_r5_rich.json` | ZCode 实际模型在 RICH-T01 上的第二次运行输出 |
| `verify_r5_rich.json` | 模型输出核验：`passed=true`，0 error，1 个重复锚点提示 |
| `run_record_r5_rich.json` | 模型、工具、哈希与状态记录 |

## 复现

```bash
python3 ../../scripts/extract_docx_judgment.py \
  --input input.json --output extracted.json

python3 ../../scripts/verify_judgment_output.py \
  --output result_fixture.json --input input.json --extracted extracted.json
```

## 结果

核验通过，0 error。T01-4 的 `显著改善` 在正文多处出现，核验器给出“竞争出现位置”提示；输出用 `paragraph_anchor` 和 P5 上下文消歧，没有盲取第一次命中。

ZCode 实际运行（`result_r5_rich.json`）给出 T01-1/T01-4 应修改、T01-2/T01-3 应保留；核验 `passed=true`，0 error，1 个重复锚点提示。这证明 r5 在表格、批注、脚注分支上也能产出可核验输出，但仍是合成夹具，不是官方案例。

夹具改编自 R4 测试套件的 `build_rich_docx` / `build_valid_output`，只用于覆盖读取分支；不把测试夹具冒充真实模型输出。
