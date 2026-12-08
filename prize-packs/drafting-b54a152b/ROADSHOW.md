# 3 分钟路演：讨论稿里的每个数、每条引用都能回到记录

## 0:00–0:30 问题

讨论段最容易写飘：把“提示具备早期密封能力”写成“证明密封更好”，把“未观察到显著差异”删掉，把 Chen 2023 的 118 mmHg 拿来和自己 142 mmHg 直接比优劣。审稿人一问“这个对比控制了什么”，作者只能回头翻记录。

这个技能把讨论稿拆成可核的句子：限定词要保留，引用必须在来源清单里，时间与条件归属要写清。

## 0:30–1:30 演示

```bash
cd prize-packs/drafting-b54a152b
python3 -I skills/scripts/drafting_audit.py check-hedging --draft input/discussion.md \
  --sources input/sources.json --output output/hedging.json --strict
python3 -I skills/scripts/drafting_audit.py verify-attribution --draft input/discussion.md \
  --sources input/sources.json --output output/attribution.json --strict
python3 -I skills/scripts/drafting_audit.py check-contract --draft input/discussion.md \
  --contract input/contract.json --output output/contract.json --strict
```

三条各 0.09 秒。hedging 保留 2 处限定（“提示”、阴性结果“未观察到统计学显著差异”）；attribution 核 1 条引用；contract 470 个非空白字符、28 词、无重大缺口；三条 0 错。

## 1:30–2:10 失败路径

把 `Chen et al. (2023)` 改成 `Wang et al. (2024)`，再跑 `verify-attribution --strict`：

```text
exit 2
unverified_or_fabricated_citation: Wang 2024, sentence 3
```

来源清单里没有这条引用，直接报；它还会核对引用的发现与时间点是否与来源记录一致。

## 2:10–2:40 收益

- 限定词与阴性结果不能静默删；删了或改成肯定句会被盯上。
- 引用必须能在 sources.json 里找到；作者、年份、发现、时间点逐项核。
- 长度与缺口按合同查；缺材料时状态必须是 partial，不硬写完整讨论。

## 2:40–3:00 边界

- 只审讨论稿与来源清单的一致性，不生成新实验数据。
- 语言润色不在范围内；它管事实与归属，不管文采。
- 示例是 holdout 材料（DRF-HO-01），不是真实投稿。

## 现场问答备料

| 问 | 答 |
|---|---|
| 和 Grammarly 有什么区别 | 语法工具不改事实；这里查限定词、引用归属与时间条件 |
| 中文稿支持吗 | 支持，示例就是中文讨论稿 |
| 引用格式要统一吗 | 只要作者+年份能在来源里匹配；格式统一另做 |
