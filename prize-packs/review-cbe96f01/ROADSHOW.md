> **v2（2026-12-08 20:20）**：审计内核新增两条硬规则（摘录不在所写行 → 错误；`supported` 下小数数值不一致 → 错误），新增真实论文示例 `example/case-real-01/`（Abraham et al. 2021，PMC8712214，CC BY），`demo/run_demo.sh` 用五种篡改证明审计会拒绝。官方模板作品文档见 `SUBMISSION.md`，运行记录见 `run-record.json`。下方为 v1 说明。

# 3 分钟路演：论文里的引文，逐字对过没有

## 0:00–0:30 问题

审稿或自查时，最容易漏的是“引文说得比原文多”：原文只在 65 岁以上人群里有效，正文写成“所有成人”；原文说风险降低，正文写成升高；引用的根本不是那篇论文；参考文献没给全文，结论却写得很确定。

这个技能把复合句拆成原子子论断，每条带手稿引文与来源引文两段逐字摘录，再给五种判定：支持、部分支持、矛盾、张冠李戴、来源不可得。

## 0:30–1:30 演示

```bash
cd prize-packs/review-cbe96f01
python3 -I skills/scripts/fact_verify_audit.py inventory --root input \
  --expected-refs input/expected_refs.json --output output/inventory.json
python3 -I skills/scripts/fact_verify_audit.py verify-checks --checks input/checks.json \
  --root input --output output/checks-audit.json --strict
python3 -I skills/scripts/fact_verify_audit.py verify-result --result input/result.json \
  --root input --output output/result-audit.json --strict
```

三条 0.09–0.10 秒。示例 5 条检查正好覆盖五种判定：1 支持、1 部分支持（overgeneralized_scope）、1 矛盾（reversed_direction_sign）、1 张冠李戴（wrong_paper_cited）、1 来源不可得（fulltext_missing，`path: null`）。inventory 报 7 个文件、2 篇可得参考、1 篇缺失；verify-result `partial`，0 错。

## 1:30–2:10 失败路径

把 CHK-01.1 的 `manuscript_quote` 改两个字符，再跑 `verify-checks --strict`：

```text
exit 2
CHK-01.1 fabricated_manuscript_quote
```

引文必须逐字出现在手稿里，改字立即报；来源引文同样查。

## 2:10–2:40 收益

- 双源逐字：手稿与来源各一段，词元边界安全，防止“截半句”。
- 原子拆解：一个复合句拆成数值、范围、方向、显著性等维度，各自判定，不一句“支持”打包。
- 缺失来源 `path: null`，不补造全文；`unverifiable` 与 `contradicted` 分开。

## 2:40–3:00 边界

- 只核引文支持关系，不替代领域判断或最终学术结论。
- 来源要真给全文；没有就标不可得，不猜。
- 示例手稿与参考是技能包自带的合成材料。

## 现场问答备料

| 问 | 答 |
|---|---|
| 和查重/引用核对工具比有什么区别 | 查重看文字重复；这里看“这句话是否被那篇论文支持”，含范围外推与方向反转 |
| 一段话引了三篇怎么办 | 拆成原子子论断，每条绑定自己的来源与引文 |
| 能不能只用摘要 | 能，但会标 `unverifiable_source_unavailable` 或 partial，不冒充全文核验 |
