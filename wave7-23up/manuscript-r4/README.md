# 有据成稿：学术论文写作与一致性核验（R4）

版本 **r4**。本目录为独立可加载的学术论文写作 Skill，入口为 `SKILL.md`；配套文档位于 `references/`，纯 Python 3.9+ 标准库零依赖审计 CLI 位于 `scripts/manuscript_audit.py`，可运行接口示例位于 `example/`。

本 Skill 聚焦提升真实学术稿件的**IMRaD 结构完整性、跨章节数值一致性（摘要↔结果↔讨论↔表格）、引文与图表零错配、论断力度克制与可编辑交付质量**，避免用冗长外源 JSON 模板挤占正文写作与审校预算。

## 目录结构

- `SKILL.md`：精简高密度 Skill 入口（54 行），明确任务边界、事实精度、学术写作规范、机械复核与现场契约交付
- `scripts/manuscript_audit.py`：零第三方依赖的一体化审计 CLI，提供三个子命令：
  - `inventory-evidence`：为输入证据文件生成相对 POSIX 路径、SHA-256 摘要及可核验数值、表格、图表、引文键与 DOI/PMID 索引（诚实标注二进制文件）
  - `audit-manuscript`：校验 IMRaD 完整性、跨章节数值/样本量/符号/单位一致性、引文/DOI/PMID 与图表交叉引用完整性、观察性研究因果越界与学术文风洁净度
  - `verify-package`：校验最终稿件、紧凑伴随 `audit_summary.json`（已验 SHA-256 的 `sources[]` 与结构化 `uncertainties[]`）及可选 `result.json`（兼容任意 `output_contract`）
- `references/artifacts.md`：Word（`.docx`）/ LaTeX / Markdown 可编辑产物与 LibreOffice + Poppler 预览核查指南
- `references/audit-rubric.md`：五维机械核查标准与常见失分陷阱速查表
- `example/`：自建最小可运行 IMRaD 示例（标明为合成示例，非正式测试案例），含已验证 SHA-256 的 `audit_summary.example.json`

## 快速运行示例

```bash
# 1. 盘点输入证据并生成 SHA-256 与数值/引文索引
python3 scripts/manuscript_audit.py inventory-evidence \
  --input-dir example/materials \
  --output /tmp/evidence_inventory.json

# 2. 审计稿件的 IMRaD、跨章节数值一致性、引文/图表与论断力度
python3 scripts/manuscript_audit.py audit-manuscript \
  --manuscript example/manuscript.example.md \
  --evidence /tmp/evidence_inventory.json

# 3. 校验整包（稿件 + audit_summary.json + result.json + SHA-256）
python3 scripts/manuscript_audit.py verify-package \
  --manuscript example/manuscript.example.md \
  --audit-summary example/audit_summary.example.json \
  --result example/result.example.json \
  --input-dir example/materials \
  --case-id EX-MANUSCRIPT-R4-001
```

## 依赖与边界

- `scripts/manuscript_audit.py` 仅使用 Python 3.9+ 标准库，无第三方包与网络依赖。
- 若任务要求生成 `.docx` 或 PDF/PNG 预览，按 `references/artifacts.md` 调用环境预装的 `python-docx`、`soffice` 与 `pdftoppm`；依赖缺失时如实记入 `uncertainties[]`，不伪造文件或渲染日志。
- 不依赖作者个人文件、凭据或隐藏案例；不预制正式案例答案，不编造评测分数。作者：张成威。
