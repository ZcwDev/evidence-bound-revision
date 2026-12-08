# library-666fefb0 奖金包

对应赛题：文献与资料自动分类 `challenge-666fefb0`，release `r5-candidate`，官方最高 68。12 月已用 2 次（68、?），剩 3 次。

## 包里有什么

```text
skills/                   r5 提交内容（SKILL.md、classify_audit.py、scorecard）
input/                    语料 5 文件、taxonomy、assignments、result
output/                   inventory、classification、result-audit + result.json
trace.clean.jsonl         真实 agent 跑三条命令与证据篡改路径，44 事件
skillpkg/                 提交用技能目录（skills/literature-auto-classify/）
run-record.json           命令、耗时、哈希、失败路径、未提交声明
ROADSHOW.md               3 分钟路演脚本与问答备料
```

## 复跑

```bash
cd prize-packs/library-666fefb0
python3 -I skills/scripts/classify_audit.py inventory --root input/corpus \
  --output output/inventory.json --strict
python3 -I skills/scripts/classify_audit.py verify-classification --taxonomy input/taxonomy.json \
  --assignments input/assignments.json --root input/corpus --min-confidence 0.7 \
  --output output/classification.json --strict
python3 -I skills/scripts/classify_audit.py verify-result --result input/result.json \
  --root input/corpus --output output/result-audit.json --strict
```

## 已验证

- 三条 0.09–0.10 秒，0 错。
- 盘点 5 文件、1 组精确重复（398 字节同 SHA）、1 个版本族（raman，2 个不同 hash）。
- 分类 5/5 分配、1 个 `needs_review`、0 错。
- result 门禁 `partial`，2 个 partial 触发项。
- 失败路径：证据逐字引文改两个字符，退出 1，报 `unverified_evidence_quote`。
- 真实轨迹 44 事件；dry-run 退出 0，bundle 396,252 字节（`35d54caa…`），4 个 expected outputs。

## 边界

- 示例语料是技能包自带的合成材料（synthetic-demo-002）。
- 不做单篇精读或文献发现。
- 没有提交，等授权。
