# search-bace1c46 奖金包

对应赛题：文献研究质量评价 `challenge-bace1c46`，release `r3-candidate`，官方最高 79。12 月已用 2 次（79、72.33），剩 3 次。

## 包里有什么

```text
skills/                   r3 提交内容（SKILL.md、quality_audit.py、appraisal_frameworks.md）
input/                    case.json + 五篇论文（RCT/队列/诊断/系统综述/摘要）
output/                   audit.json、grade、五份 route、result.json
trace.clean.jsonl         真实 agent 跑 route/grade/audit 与结论篡改路径，34 事件
skillpkg/                 提交用技能目录（skills/literature-research-quality-appraisal/）
run-record.json           命令、耗时、哈希、失败路径、未提交声明
ROADSHOW.md               3 分钟路演脚本与问答备料
```

## 复跑

```bash
cd prize-packs/search-bace1c46
python3 -I skills/scripts/quality_audit.py route --design rct > output/route-rct.json
python3 -I skills/scripts/quality_audit.py grade --design rct --framework RoB2 \
  --downgrades 1 --upgrades 0 > output/grade-rct.json
python3 -I skills/scripts/quality_audit.py audit input/result.json --input-case input/case.json \
  --source-text input/paper_a_rct.md --source-text input/paper_b_cohort.md \
  --source-text input/paper_c_diagnostic.md --source-text input/paper_d_review.md \
  --source-text input/paper_e_abstract.md --strict > output/audit.json
```

## 已验证

- route 0.11 秒：RoB 2 + CONSORT，5 个必需域。
- grade：High 降 1 级 → Moderate。
- audit 0.12 秒：5 篇记录、5 个源文件映射、0 错 0 警告。
- 失败路径：A 篇 `overall_risk` 从 high 改 low，退出 1，报 `overall_aggregation_mismatch`。
- 真实轨迹 34 事件；dry-run 退出 0，bundle 353,430 字节（`2dadc7d3…`），8 个 expected outputs。

## 边界

- 五篇论文来自 holdout，用于演示逐篇隔离与框架路由，不是真实投稿。
- 只做方法学评价，不做翻译或文献发现。
- 没有提交，等授权。
