# 文字修正与中英双语排版

## 好任务

修科研图里的乱码、tofu、ASCII 下标、`degC`/`uM` 与错译术语，统一中英术语表与 CJK+Latin 字体回退；只改指定 text 节点，非文本图元不动，数值未授权不得改。

## 好作品

`skills/scripts/svg_text_repair.py` 先 inspect 再 apply，输出修复 SVG 与逐条 ledger；`text_repair_audit.py` 三道门禁核对修复账本、图元保持与契约。合成 19 个 text、7 条修复 1.5 秒完成，审计 0 错。

## 好效果

10→50 μM 未授权时报 `NUMERIC_DRIFT` 退出 1；未知 text id 报 `UNMATCHED_REPAIR`；篡改 result 哈希报 `SHA256_MISMATCH`。示例为合成 SVG，标 SYNTHETIC。
