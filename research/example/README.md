# 最小可运行示例（仅作接口与流程示意）

> **声明**：本目录中的所有语料、筛查记录与论断均为人工构造的**最小示意示例**，仅用于演示 `reconcile.py` 的三步调用方式与输入输出格式，**不是**正式评测案例，亦不得冒充正式结果。

## 示例结构

- `corpus/`：4 份合成文本文献，其中 `01_study_alpha_conf.txt`（`R1`）与 `02_study_alpha_full.txt`（`R2`）属于同一研究 `S1` 的两份报道，`03_study_beta.txt`（`R3`）为独立研究 `S2`，`04_review_gamma.txt`（`R4`）在全文阶段因非原始实证研究被排除。
- `screening.json`：6 条筛查记录（包含 1 条 DOI 重复 `R6`、1 条全文不可得 `R5`、1 条全文排除 `R4`、3 份纳入报道对应 2 项独立研究 `S1`/`S2`）。
- `claims.json`：2 条已回链到独立纳入研究与具体定位的示意综合论断。

## 运行示例

在 `submission/` 目录下执行（输出写入临时目录以保持仓库清洁）：

```bash
TMPDIR=$(mktemp -d)

# 1. 冻结语料清单并读取 registry_sha256
INTAKE_OUT=$(python3 reconcile.py intake \
  --source-root example/corpus \
  --out "$TMPDIR/intake.json" \
  --version example-v1)
echo "$INTAKE_OUT"
INTAKE_SHA256=$(python3 -c 'import json,sys; print(json.loads(sys.argv[1])["registry_sha256"])' "$INTAKE_OUT")

# 2. 对账 PRISMA 计数与来源哈希绑定
python3 reconcile.py example/screening.json "$TMPDIR/screening-counts.json" \
  --source-root example/corpus \
  --registry "$TMPDIR/intake.json" \
  --registry-sha256 "$INTAKE_SHA256"

# 3. 校验论断回链与研究级防重复计数
python3 reconcile.py claims \
  --screening example/screening.json \
  --claims example/claims.json \
  --out "$TMPDIR/claims-audit.json"
```

## 示意预期输出

- Step 1：`record_count = 4`，生成 `intake.json` 并输出 64 位 `registry_sha256`。
- Step 2：`identified = 6`、`duplicates = 1`、`title_screened = 5`、`fulltext_sought = 5`、`fulltext_unavailable = 1`、`fulltext_assessed = 4`、`fulltext_excluded = 1`、`included_reports = 3`、`included_studies = 2`。
- Step 3：`status = "claims_verified"`，`claim_count = 2`，`included_study_ids_cited = ["S1", "S2"]`，`multi_report_studies_in_corpus = {"S1": ["R1", "R2"]}`，`double_counting_flags = []`。
