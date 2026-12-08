# reading-95061011 奖金包

对应赛题：多文档对比与综合 `challenge-95061011`，release `r7-candidate`，官方最高 73。12 月已用 2 次（72.67 最高），剩 3 次。

## 包里有什么

```text
skills/                   r7 提交内容（SKILL.md、multidoc_audit.py、scorecard）
input/                    r7 holdout 交付的 result.json 与 synthesis_report.md
output/                   audit.json + result.json + synthesis_report.md
trace.clean.jsonl         真实 agent 跑 audit 与状态篡改路径，49 事件
skillpkg/                 提交用技能目录（skills/multidoc-comparison-synthesis/）
run-record.json           命令、耗时、哈希、失败路径、未提交声明
ROADSHOW.md               3 分钟路演脚本与问答备料
```

## 复跑

```bash
cd prize-packs/reading-95061011
python3 -I skills/scripts/multidoc_audit.py audit --result input/result.json --strict > output/audit.json
```

## 已验证

- audit 0.11 秒，退出 0，0 错。
- 3 篇文档、56 个 primary 单元格、6 个缺席格；1 个可比子集、10 个不可比项；`pooling_decision: not_pooled`。
- 缺席格分两类：整篇缺席定位与作者陈述锚点（如 `paper_a_zhang2023.md#L6`）。
- 失败路径：status 从 partial 改 complete，退出 1，报 `DISHONEST_COMPLETE_STATUS`。
- 真实轨迹 49 事件；dry-run 退出 0，bundle 562,419 字节（`ed441f7a…`），3 个 expected outputs。

## 边界

- 源文档未随包；审计做自洽与缺席一致性检查。
- 只做多文档对比与审计，不替代单篇精读。
- 没有提交，等授权。
