# library-2bfd9194 奖金包

对应赛题：资料管理 `challenge-2bfd9194`，release `r9-candidate`，官方最高 72 分（距第一 3.0），Law-8 盲评 r9 46.0/50、r9v2 45.2（持平，保留 r9）。

## 包里有什么

```text
skills/                  r9 提交内容（SKILL.md、archive.py、library_verify.py、bibmeta.py、paths.py）
input/metadata.json      版本声明：v1、v5、别名、交接说明的 project/type/group/version
corpus/                  真实交接目录：arXiv 1706.03762 v1 与 v5 PDF、一份重复件、交接说明
output/                  盘点、归档、校验的原始产物（含本机路径，只在本机看）
evidence/portable/       去掉本机路径的副本，对外展示用（不随 outputs 提交）
run-record.json          命令、耗时、哈希、失败路径、来源与未提交声明
ROADSHOW.md              3 分钟路演脚本与问答备料
```

## 复跑

```bash
cd prize-packs/library-2bfd9194
python3 skills/scripts/library_verify.py inventory --root corpus --output output/inventory.json
python3 skills/archive.py corpus output/archive --metadata input/metadata.json
python3 skills/scripts/library_verify.py verify-archive --manifest output/archive/result.json \
  --archive-root output/archive --source-root corpus --strict --output output/verify.json
```

## 已验证

- 盘点 0.04 秒：4 个文件、1 组精确重复、0 个同名冲突。
- 归档 0.04 秒：3 个唯一内容、1 个别名合并、1 条 v1→v5 版本边（v2–v4 标为未提供）、0 issue。
- 校验 0.04 秒：`--strict` 退出 0，0 错 0 警告，`SHA256SUMS.txt` 3 条逐项对上。
- 失败路径：删掉归档里的 `attention_v1.pdf`，退出 1，报 `missing_archived_file` 与 `sha256sums_missing_file`。

## 边界

- 输入是公开 arXiv 论文的两版 PDF，用于演示；PDF 不进提交包，对外分发以 arXiv 许可为准。
- 版本关系来自 `input/metadata.json` 的声明（依据交接说明），脚本不猜正式版。
- 真实轨迹 76 事件，`trace validate` 返回 `valid: true`；`submit --dry-run` 退出 0，bundle 9,188,892 字节，7 个 expected outputs。
- 没有提交，等授权。
