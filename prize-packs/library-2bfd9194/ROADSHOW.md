# 3 分钟路演：合作者交接的资料归档

## 0:00–0:30 问题

合作者发来一个压缩包：预印本 v1、v5，一个微信传的重复件，还有一份交接说明。直接解压进项目盘，过两周就分不清哪份是最新、哪份是重复下载；想回退到 v1 又怕已经覆盖。

这个技能把交接变成可核对的归档：逐文件 SHA-256、精确重复合并成别名、版本链保留两版、落盘路径可逆、附 `SHA256SUMS.txt`，最后独立校验一遍。

## 0:30–1:30 演示

```bash
cd prize-packs/library-2bfd9194
python3 skills/scripts/library_verify.py inventory --root corpus --output output/inventory.json
python3 skills/archive.py corpus output/archive --metadata input/metadata.json
python3 skills/scripts/library_verify.py verify-archive --manifest output/archive/result.json \
  --archive-root output/archive --source-root corpus --strict --output output/verify.json
```

实测三步各 0.04 秒。4 个文件、12.8 MB，结果：3 个唯一内容、1 个重复件合并为别名、1 条版本边（v1 → v5，v2–v4 标记为未提供）、2 个版本节点。校验退出 0，0 错 0 警告，`SHA256SUMS.txt` 3 条逐项对上。

归档结构是 `<project>/<type>/<sha256>/<原文件名>`，中文名和空格原样保留，源文件不动。

## 1:30–2:10 失败路径

删掉归档里的 `attention_v1.pdf` 再校验：

```text
exit 1
missing_archived_file
sha256sums_missing_file
```

不是“大概齐”，是逐文件对哈希、对清单。复制丢文件、盘损坏、手动改名都能被抓到。

## 2:10–2:40 收益

- 重复件不再靠文件名猜，SHA-256 相同才合并；版本不同 hash 一定保留两版。
- 版本链写明 `supersedes` 与缺失区间（v2–v4），评审能看到“为什么只有两版”。
- 恢复有据：清单里有源路径→归档路径的映射和 `SHA256SUMS.txt`，换机器也能核。

## 2:40–3:00 边界

- 版本关系来自交接说明的声明，脚本不猜“哪个是正式版”；没声明的组只按内容分组，不编版本号。
- 只做本地文件，不连网盘、不合并云端版本。
- 这次输入是 arXiv 公开论文的两版 PDF，用于演示；提交包不带 PDF。

## 现场问答备料

| 问 | 答 |
|---|---|
| 和 `git-annex` / `DataLad` 有什么区别 | 不要求对方装工具、建仓库；面向“合作者丢来一个文件夹”的场景，产出人可读的 JSON 清单与校验和 |
| 文件改了但没改 hash 怎么办 | SHA-256 变了一定能发现；hash 不变就是字节相同，内容没变 |
| 能不能批量几千个文件 | 盘点与归档是线性的，实测 4 个 12.8 MB 文件 0.04 秒；大目录的瓶颈在磁盘 I/O，不在脚本 |
