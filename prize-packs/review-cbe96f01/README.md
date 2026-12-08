> **v2（2026-12-08 20:20）**：审计内核新增两条硬规则（摘录不在所写行 → 错误；`supported` 下小数数值不一致 → 错误），新增真实论文示例 `example/case-real-01/`（Abraham et al. 2021，PMC8712214，CC BY），`demo/run_demo.sh` 用五种篡改证明审计会拒绝。官方模板作品文档见 `SUBMISSION.md`，运行记录见 `run-record.json`。下方为 v1 说明。

# review-cbe96f01 奖金包

对应赛题：引文与事实核验 `challenge-cbe96f01`，release `r3-candidate`，官方最高 78。12 月已用 2 次（75.33、?），剩 3 次。

## 包里有什么

```text
skills/                   r3 提交内容（SKILL.md、fact_verify_audit.py、scorecard）
input/                    合成手稿、checks、result、expected_refs、两篇参考
output/                   inventory、checks-audit、result-audit + result.json
trace.clean.jsonl         真实 agent 跑三条命令与引文篡改路径，48 事件
skillpkg/                 提交用技能目录（skills/citation-fact-verification/）
run-record.json           命令、耗时、哈希、失败路径、未提交声明
ROADSHOW.md               3 分钟路演脚本与问答备料
```

## 复跑

```bash
cd prize-packs/review-cbe96f01
python3 -I skills/scripts/fact_verify_audit.py inventory --root input \
  --expected-refs input/expected_refs.json --output output/inventory.json
python3 -I skills/scripts/fact_verify_audit.py verify-checks --checks input/checks.json \
  --root input --output output/checks-audit.json --strict
python3 -I skills/scripts/fact_verify_audit.py verify-result --result input/result.json \
  --root input --output output/result-audit.json --strict
```

## 已验证

- 三条 0.09–0.10 秒，0 错。
- 5 条检查覆盖五种判定：supported / partially_supported / contradicted / misattributed_citation / unverifiable_source_unavailable。
- 失真类型：overgeneralized_scope、reversed_direction_sign、wrong_paper_cited、fulltext_missing。
- 7 个文件、2 篇可得参考、1 篇缺失（`path: null`）。
- 失败路径：CHK-01.1 手稿引文改两个字符，退出 2，报 `fabricated_manuscript_quote`。
- 真实轨迹 48 事件；dry-run 退出 0，bundle 347,263 字节（`1009bb70…`），4 个 expected outputs。

## 边界

- 示例手稿与参考是合成材料。
- 只核引文支持关系，不替代领域判断。
- 没有提交，等授权。
