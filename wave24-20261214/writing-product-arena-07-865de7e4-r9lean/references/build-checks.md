# 构建与检查参考

所有命令均为形式示例。先看提供的工程说明和实际可用工具，使用本轮真实入口、输出目录与日志；文件名不是固定案例答案。

## 选择现有工具

优先使用模板指定的引擎与已提供构建配置。常见形式：

```text
latexmk -pdf -interaction=nonstopmode -halt-on-error -file-line-error -outdir=build main.tex
latexmk -xelatex -interaction=nonstopmode -halt-on-error -file-line-error -outdir=build main.tex
```

没有latexmk时可按工程需要手动编译，例如PDFLaTeX → BibTeX → PDFLaTeX → PDFLaTeX，或相应的XeLaTeX/Biber链。实际没有书目时不机械运行书目工具；aux里仍有未解析项时继续核对根因，而不是无穷重复。

若现场提供Tectonic且其缓存/资源满足工程，也可使用它；先查看实际帮助和版本，按现场缓存与联网边界运行。不把网络安装或作者机器的TeX目录当隐含依赖。

调用编译器时尽量使用程序参数数组和明确cwd，避免文件名被shell当代码解释。按提供的权限和网络条件执行，不额外改变全局配置。

## 每轮保留真实记录

- 主入口、引擎与版本，实际命令和工作目录。
- 编译返回码、stdout/stderr和生成的`.log`。
- 第一项根因、实际修复位置、修改理由和之后的结果。
- 书目/交叉引用的实际轮次与最终未决项。
- 最终产物及SHA256（如需），由真实文件计算。

日志应来自实际执行，不是手工撰写“passed”。最终构建使用独立输出目录，避免上次成功的PDF掩盖本次失败；原输入仍作只读依据。

## 检查源与PDF

```text
pdfinfo output.pdf
pdftotext -layout output.pdf output.txt
pdftoppm -png output.pdf output-page
```

核对页数和关键文本、公式/表格/引用对应，再实际查看预览。数学抽字可能顺序不直观，不能只靠抽字证明符号、上下标或版面正确。预览须来自实际最终PDF。

对比原稿与改稿可用文本diff；对公式、表格和书目还需核对语义，不能用“改动行数少”代替正确性。缺失材料、缺包、字体或工具按实际情况记录。不可用资源不能凭空补成科学证据。
