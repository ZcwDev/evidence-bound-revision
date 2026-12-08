# 3 分钟路演：文献库整理，别靠文件名猜

## 0:00–0:30 问题

合作者丢来一个资料文件夹：预印本 v1、正式版、一份重复下载、一个中文综述、一份没写类别的笔记。按文件名分类，`raman_published_copy.md` 和 `raman_published_v2.md` 会被当成两篇不同文章；按内容分类，又容易把边界笔记硬塞进某个类。

这个技能按内容分类，同时保留重复与版本关系，每条分类必须带原文逐字证据。

## 0:30–1:30 演示

```bash
cd prize-packs/library-666fefb0
python3 -I skills/scripts/classify_audit.py inventory --root input/corpus \
  --output output/inventory.json --strict
python3 -I skills/scripts/classify_audit.py verify-classification \
  --taxonomy input/taxonomy.json --assignments input/assignments.json \
  --root input/corpus --min-confidence 0.7 --output output/classification.json --strict
python3 -I skills/scripts/classify_audit.py verify-result --result input/result.json \
  --root input/corpus --output output/result-audit.json --strict
```

三条 0.09–0.10 秒。盘点 5 个文件，识别 1 组精确重复（两个 398 字节文件同 SHA）与 1 个版本族（`raman` 下 2 个不同 hash）；分类审计 5/5 分配、1 个 `needs_review`、0 错；result 门禁 `partial`，0 错。

## 1:30–2:10 失败路径

把第一条分类证据的逐字引文改两个字符，再跑 `verify-classification --strict`：

```text
exit 1
unverified_evidence_quote
```

分类理由必须能在原文里逐字找到；编引文立即报。

## 2:10–2:40 收益

- 精确重复只按 SHA-256 合并；同名不同 hash 的预印本/正式版保留为版本族，不覆盖。
- 每条分类带两层证据（标题行 + 正文行）、置信度与理由；边界文件进 `needs_review`。
- 落盘路径可逆，`change_records` 记源→目标映射与回滚。

## 2:40–3:00 边界

- 不做单篇精读、翻译或文献发现。
- 空文件、损坏文件、无文本层扫描件标 `unreadable`，不硬分类。
- 示例语料是技能包自带的合成材料。

## 现场问答备料

| 问 | 答 |
|---|---|
| 和 Zotero 自动归档比有什么区别 | Zotero 靠元数据与规则；这里按内容判定，并要求逐字证据与重复/版本账本 |
| 中文文件名支持吗 | 支持，UTF-8 路径安全；示例里有中文综述 |
| 能不能自定义分类 | 能，taxonomy.json 定义层级与受控标签，越界标签直接报 |
