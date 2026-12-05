# 有据成稿：学术论文写作（R3）

版本 **r3**。将本目录作为一个独立 Skill 加载，入口为 `SKILL.md`；配套参考位于 `references/`，零依赖三向一致性核对脚本位于 `scripts/check_manuscript_consistency.py`，最小可运行接口示例位于 `example/`。用于依据给定科研材料生成、修订或整理可编辑学术文稿，强制建立机器可核验的逐字溯源映射，并在交付前执行正文↔表格↔来源/引文三向核对。

## 目录结构

- `SKILL.md`：Skill 本体（入口、结构化 `evidence_map` 契约、写作与修订边界、交付前核对流程）
- `references/artifacts.md`：Word / Markdown / LaTeX / PDF 预览产物生成与版面复核参考
- `references/output-checklist.md`：交付前逐项自查清单
- `references/scorecard.md`：公开评分维度与本包证据位置对照表（不自评分）
- `scripts/check_manuscript_consistency.py`：零第三方依赖的一键核对脚本，校验严格 JSON、契约字段、`evidence_map` 原文逐字引文匹配及正文/参考文献引用一致性
- `example/`：自建最小可运行接口示例（标明为示例，非正式测试案例）

## 使用与调用

输入为现场 `case.json`、`task.md`、输出契约、研究记录、原始数据表、文献条目、图表及已有稿件/模板。执行流程：

1. 先读 `case.json` 与 `task.md`，确认动作类型（撰写/修订/校对）、语言、锁定范围与必填契约字段；
2. 仅从有效原始材料提取事实并计算统计量（区分独立样本量与技术重复、Mean±SD 与 Median [IQR]），为每条主要数值、边界与引用写入带 `source_file`、`location`、`verbatim_quote`、`derivation`、`citation_key` 的 `evidence_map`；
3. 生成可编辑文稿与 `result.json`，按需输出 PDF/PNG 预览；
4. 运行机械核对脚本确认 0 issues 后再交付：

```bash
python3 scripts/check_manuscript_consistency.py \
  --result example/result.example.json \
  --input-dir example \
  --manuscript example/manuscript.example.md \
  --case-id EX-MANUSCRIPT-R3-001
```

## 依赖与环境边界

- 本方法文本与 `scripts/check_manuscript_consistency.py` 仅依赖 Python 3.9+ 标准库，无第三方包或外部网络依赖。
- 若具体任务要求生成 `.docx` 或 PDF/PNG 预览，优先复用运行环境预装的 `python-docx`、LibreOffice（`soffice`）和 Poppler（`pdftoppm`）；依赖缺失时如实记录受限项，不伪造文件或渲染日志。
- 不依赖作者个人文件、凭据或隐藏案例；不预制正式案例答案。

## 自查与限制

- 交付前对照 `references/output-checklist.md` 核查：样本量与统计口径一致、锁定段逐字保留、观察性研究不升格因果、缺失 DOI 与伦理/资助信息标明「待作者确认」、无材料外新增事实。
- 本 Skill 不替代专业同行评议或实验真实性认证；平台固定案例与 A/B 增益由平台在正式评测环境独立记录。作者：张成威。
