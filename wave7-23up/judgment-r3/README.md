# 语境判别：使用与复现说明（r3）

本目录为科研写作“语境判别：逐候选决定与保护依据”（`ai-53cb5f80`）的独立 Skill 包（版本 `r3`），入口为同目录 [SKILL.md](SKILL.md)。全程仅依赖 Python 3 标准库，无第三方包、无个人路径、无联网依赖。

## 目录结构

- `SKILL.md`：Skill 主指令与工作流入口。
- `scripts/extract_docx_judgment.py`：纯标准库 DOCX + `input.json` 确定性提取器（`judgment-extract/v3`）。
- `scripts/verify_judgment_output.py`：纯标准库输出契约校验器（强制结构化证据、原生批注溯源与隔离、竞争段落消歧引用、ID 对账、严格二元与诚实降级）。
- `references/scorecard.md`：逐项语境判断核对表、严重误伤防线与 r3 证据/批注/注脚规范。
- `example/`：最小合成示例（明确标注为合成示例，不含任何固定案例原稿或答案）。

## r3 相对 r2 的核心增强

1. **高亮机制精确区分**：独立识别 `w:highlight`、`w:shd` 及二者叠加（`both`），在每条高亮与 `highlight_summary` 中分别统计，不再混为一谈。
2. **原生批注完整归属与隔离**：捕获 `word/comments.xml` 的 `comment_id`、`author`、`date`、`comment_text` 与 `anchored_text`，强制标记 `is_body_text: false` / `is_comment: true`；校验器强制要求关联批注在 `source_evidence` 中原字引用（含 `comment_id`、`is_comment: true`、`author`），并在 `handling_direction` 中声明非正文隔离护栏。
3. **脚注/尾注精确归属**：解析 `word/footnotes.xml` 与 `word/endnotes.xml`（过滤内置分隔符），同时记录 XML ID 与正文出现顺序，自动标记 ID/顺序不一致。
4. **指令与账本审计留痕**：输出 `common_instructions_log`（记录共用指令文件读取状态与哈希）及 `candidate_ledger_check`（证明非候选段落未被误增为候选）。
5. **结构化原文证据与消歧审计**：`source_evidence` 强制为 `[{location, quote, is_comment?, comment_id?, author?}]` 对象数组（拒绝扁平字符串）；重复锚点消歧时强制要求原字引用 `competing_occurrences` 竞争段落上下文。

## 调用方式

1. **提取原稿与候选账本**（所有相对路径均相对 `input.json` 解析，与当前工作目录无关）：

```bash
python3 scripts/extract_docx_judgment.py \
  --input /path/to/case/input.json \
  --output /path/to/work/extracted.json
```

2. **按 `SKILL.md` 与 `references/scorecard.md` 完成逐候选判断**，写出符合 r3 输出契约的 `output.json`。

3. **运行交付前确定性校验**：

```bash
python3 scripts/verify_judgment_output.py \
  --output /path/to/work/output.json \
  --input /path/to/case/input.json \
  --extracted /path/to/work/extracted.json
```

退出码为 `0` 表示结构、ID 对账、二元标签、结构化原文引文溯源、批注隔离、竞争段落消歧与禁改写规则全部通过；非 `0` 时按报错逐项修复。

## 异常与缺失处理

- 若 `input.json` 指向的 DOCX 缺失、损坏或无法解析，提取脚本不会崩溃，而是输出 `status: "unable_to_judge"`（或 `"partial"`）及 `missing_files` / `uncertainties`。
- 若个别候选锚点在正文中重复且缺乏批注/高亮/段落线索无法唯一消歧，提取脚本会将其记入 `unresolved_anchors` 与 `uncertainties`，绝不盲选全文第一次命中。
- 在上述缺失或不可读场景下，最终输出必须将 `status` 标为 `partial` 或 `unable_to_judge` 并给出非空 `uncertainties`；校验脚本会拒绝将缺失材料标记为 `completed` / `成功`。

## 限制与复现说明

- 本包不包含任何固定案例（C01—C03）原稿、答案或内部评审标签；`example/` 仅用于演示 r3 输入输出契约。
- 确定性脚本负责消除读取遗漏、高亮机制混淆、批注混入正文、分组拆错、重复锚点误配、扁平证据字符串、非二元标签、虚构引文与越界整句改写等工程错误；语义层面的学术语境判断仍依赖阅读完整上下文与专业复核。
- 运行记录请保留 `input.json` 与 DOCX 的 SHA-256（提取脚本已自动计算）、模型与工具配置、校验报告及异常状态，未获得参数标注“未报告”。
