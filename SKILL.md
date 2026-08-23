---
name: wiz-to-obsidian
description: 把为知笔记(WizNote)直接转换为 Obsidian Markdown 笔记(两种入口: 给为知笔记数据目录直接读 .ziw 与 index.db, 或处理手工导出的 .html 网页)：正文转 Markdown、图片本地化(本地资源/base64/远程下载/懒加载)、附件(pdf/docx等)迁移、统一 ![[wiki 嵌入]]、frontmatter 带 DB 真实创建时间与标签，转换后自动审计断链与孤立附件。当用户要求"迁移为知笔记""把为知笔记导入 Obsidian"或给出一个含 .html 文件的目录时使用。
---

# 为知笔记/网页 -> Obsidian 笔记转换 (wiz-to-obsidian)

## 何时使用

两种入口，按用户给的输入选择：

1. **为知笔记数据目录**（首选，无需在客户端手工导出）：用户给出类似 `C:\data\wiz\Data\darkmi@126.com` 的账号目录（内含 `index.db` + 若干 `.ziw`）。用 `scripts/wiz2obsidian.py`。
2. **手工导出的 html 目录**：用户已从为知导出/浏览器另存为 `.html`（含 `*_files` 资源目录）。用 `scripts/html2obsidian.py`。

典型指令：
- "把为知笔记迁移到 Obsidian"（配合用户提供的为知数据目录）
- "把这个目录里的网页转成笔记，放到 Obsidian 的 xx 文件夹"
- "把这些 html 剪藏导入 vault"

## 转换能力

- **编码识别**：UTF-16 BOM（为知导出 html 与 .ziw 内的 index.html 均为此格式）-> UTF-8-sig -> GB18030 -> UTF-8 兜底
- 正文转 Markdown（ATX 标题、`-` 列表）
- **图片本地化**四种来源：`_files`/`index_files` 相对路径 / `data:base64` 内嵌 / 远程 URL 下载 / 懒加载 `data-src`
- 统一 `![[...]]` wiki 嵌入（规避路径含空格导致图片不显示）
- 文件名清洗 Windows 非法字符与 wiki 敏感字符（`# ^ [ ] | ()` 等）
- 布局容错：跳过极小占位图；拆开含图的 `<table>`、标题、`<pre>/<code>` 伪结构
- 自动去除源文件里已损坏的 `U+FFFD` 字节
- frontmatter（title / source / created / tags）；wiz 入口的 created/tags/source 来自 index.db
- 标题只存 frontmatter，正文不注入 `# 标题`；正文首行若与标题重复会被去除
- **wiz 入口**：真实附件（pdf/docx/xlsx/xmind 等）从 `<笔记名>_Attachments/` 复制到 attachments 下，正文末尾自动补 `## 附件` 链接（pdf/mp4/mp3 用 `![[...]]` 内嵌，其余用 `[[...|文件名]]`）
- 末尾自动审计：断链、孤立附件、空文件、签名不符、乱码字符、含空格链接

## 环境准备

依赖 Python 3.8+ 和三个库。检查（**Windows 用 `python`，macOS/Linux 用 `python3`**）：

```bash
python -c "import bs4, markdownify, lxml; print('ok')"
```

若缺失则安装：

```bash
python -m pip install --quiet beautifulsoup4 markdownify lxml
```

脚本自带依赖检查：缺失时会直接打印安装命令并退出，不会抛裸 traceback。

## 入口一：为知笔记数据目录（wiz2obsidian.py）

```bash
python scripts/wiz2obsidian.py --wiz "<为知账号数据目录>" --dest "<vault 相对目标目录>" --vault "<vault 根目录>"
```

示例：

```bash
python scripts/wiz2obsidian.py --wiz "C:/data/wiz/Data/darkmi@126.com" --dest "98.待整理/为知笔记" --vault "D:/my-vault" --skip-remote
```

工作方式：

- 复制 `index.db`（连同 wal/shm）到临时目录再读，不碰在用的库；从 `WIZ_DOCUMENT` 取每篇的标题、目录、创建时间、来源 URL、标签。
- 逐篇解压 `<location>/<DOCUMENT_NAME>.ziw`（本质是 zip，内含 UTF-16 的 `index.html` + `index_files/` 图片），复用 html2obsidian 的转换管线。
- 为知的目录结构（`DOCUMENT_LOCATION`，如 `/我的日记/`）映射为 `--dest` 下的子目录，每个目录有独立的 `attachments/`，并逐目录审计。
- 回收站笔记默认排除（location 含 `Deleted Items` 或在 `WIZ_DELETED_GUID` 里）；`--include-deleted` 可带上。
- 无标签的笔记以所在目录名兜底作为 tag。

可选开关：

- `--skip-remote`：跳过远程图片下载、保留原 URL。**老剪藏大批量必用**（外链大多已失效/防盗链）。本地 .ziw 里的图片不受影响，仍会全部本地化。
- `--skip-existing`：目标同名笔记已存在则跳过（断点续跑）。
- `--location 我的日记`：只转换指定为知目录。**写成不带斜杠的形式**——Git Bash 会把 `"/我的日记/"` 误转成 `C:/Program Files/Git/我的日记/`（MSYS 路径转换），脚本对末段名做了兜底匹配，但不带斜杠最稳。
- `--list`：只列出笔记清单（标题/标签/创建时间/附件数）不转换，适合先向用户汇报规模再动手。

## 入口二：手工导出的 html 目录（html2obsidian.py）

```bash
python scripts/html2obsidian.py --src "<源目录绝对路径>" --dest "<vault 相对目标目录>" --vault "<vault 根目录>"
```

示例：

```bash
python scripts/html2obsidian.py --src "C:/data/wiz/写作者" --dest "98.待整理/写作者" --vault "D:/my-vault"
```

脚本只处理 `--src` 的**单层目录**（不递归）。每次转换一个目录，输出到 `--dest`，附件落在 `--dest/attachments/<笔记名>/` 下。

### 可选开关

- `--skip-remote`：同上。
- `--skip-existing`：目标同名笔记已存在则跳过（断点续跑）。**注意**：同目录两篇 HTML 标题清洗后同名时（第二篇本应落成 `X (2).md`），该开关只查 `X.md` 会把第二篇误跳过--对账（逐目录比对 html 数 vs md 数）发现缺失后，清空该目录重跑（不带此开关）即可。

### 递归子目录

源含子文件夹时，枚举各层目录（**排除 `*_files` 资源目录**--里面也可能有 .html 碎片），逐目录调用并映射目标子路径：

```bash
find "<src>" -type f -name "*.html" -printf "%h\n" | grep -v '_files$' | sort -u
```

在 bash while-read 循环里调用 python 必须加 `< /dev/null`，否则 python 会吞掉循环的 stdin（目录清单），跑完第一个目录就退出：

```bash
find "$SRC" -type f -name "*.html" -printf "%h\n" | grep -v '_files$' | sort -u |
while IFS= read -r d; do
  rel="${d#"$SRC"/}"
  python scripts/html2obsidian.py --src "$d" --dest "98.待整理/$rel" --vault "$VAULT" < /dev/null
done
```

## 转换后验收

1. 检查审计输出：`断链 0 | 孤立附件 0` 为合格。
2. 对账：wiz 入口逐目录比对目标 `.md` 数 vs `--list` 里该目录的笔记数；html 入口比对源 `.html` 数（不含 `*_files` 内碎片）。`X (2).md` 是合法的撞名编号，不算重复；md 数恰为源数的 2 倍才是重复（见附录）。
3. 用户反馈"图片不显示"时：先确认图片文件是否已生成到 `attachments/`；路径含空格时确认用的是 `![[wiki 嵌入]]` 而非 Markdown 链接。
4. 含 `#t数字` 之类锚点的链接（如 CSDN 目录）是页内跳转残留，审计里表现为少量"空格链接"，无害。

## 已知坑（领域知识，勿重复踩）

为知数据目录（wiz 入口专属）
- **`.ziw` 就是 zip**，内含 `index.html`（UTF-16）+ `index_files/`（UUID 命名的图片）。解压后走 html 管线即可。
- **ziw 文件名必须用 `WIZ_DOCUMENT.DOCUMENT_NAME` 反查**，不能用标题猜：落盘文件名被清洗过（`%`->`-`），且标题本身可含 `@日期` 后缀（文件名会出现 `@20221108@20221108` 双后缀）。
- **`DT_MODIFIED` 不可用**（同步会把全部笔记刷成同一时间），`created` 必须取 `DT_CREATED`。
- **index.db 带 WAL 且可能被客户端占用**：直接只读打开易失败，先连同 `-wal/-shm` 复制到临时目录再打开。
- **附件实体在 `<location>/<ziw名>_Attachments/`**，DB 里只有文件名清单；转换时整个目录照搬，文件名过 sanitize 后入 wiki 链接。
- **Git Bash 的 MSYS 路径转换**会把 `--location "/我的日记/"` 改写为 `C:/Program Files/Git/我的日记/`，传不带斜杠的目录名。

编码与内容
- **为知导出的 .html 是 UTF-16 编码（BOM）**，必须 BOM 优先解码，否则全文乱码且图片全丢。
- 图片懒加载在 `data-src` / `data-original`，不在 `src`。
- 原文 emoji 可能已在导出时损坏为 `U+FFFD`（字节 `fd ff`），属源文件缺陷，无法恢复；脚本会自动去除。
- CSDN 等代码页大量用 `&nbsp;` 做缩进，markdownify 会转成 `\xa0`，几万处；文件名若没归一化 NBSP 会造成"文件名含 NBSP、嵌入路径含空格"的断链--脚本在 `sanitize()` 里先把 `\xa0`->空格。

链接与文件名
- 文件名/路径中的 `# [ ] |` 会破坏 wiki 链接与 Markdown 链接，需清洗。
- 标题里的 **ASCII 括号 `()`** 会截断 markdown 图片链接正则 `![](...)` 的匹配（`[^)]+?` 在路径中的 `)` 处断开）--文件名清洗需把 `()` 一并替换为 `_`。全角 `（）` 无碍。
- **markdownify 误解析代码里的 `operator[](...)`**：会生成空文本链接 `[](const K & key)`，应剔除（注意用 `(?<!\!)` 排除图片 `![](...)`）。
- CSDN 代码块工具条残留的锚点链接（`[view plain](# "view plain")`、`[copy](# "copy")` 等）应整条剔除。
- **畸形 wiki 嵌入**：图片 alt 文本本身含方括号（如知乎公式图）时 markdownify 产出 `![[公式]](url)`，wiki 转换正则匹配不上，需先归一为普通 markdown 图片语法。

布局容错
- **老式表格布局网页**（360doc、台湾 Webhospital 等）：正文图片常包在 `<table><td>` 里，markdownify 转 pipe 表格时会整段吞掉图片--需拆表。
- **微信/公众号页脚**：作者头像、二维码常被 `<h1>`/`<pre>`/`<blockquote>` 多层包裹，markdownify 会当作标题/代码块吞掉图片--需拆开这些伪结构。
- **占位/装饰图**：`width/height` 为个位数~十几像素的小图是布局占位符，非内容，应跳过以免成为孤立附件。

写盘与审计
- **图片文件名截断撞名**：sanitize 截断 stem 会让 `..._720w.jpg` 和 `..._720w_2.jpg` 撞名--写盘时若按 fname 写，第二幅会覆盖第一幅且引用断链。修复：按 `rel_path()` 生成的实际文件名（含 `01_` 前缀）写盘。
- **审计孤立附件要 `f.is_file()`**：附件文件夹名含点（如 `.NET`）时 `rglob("*.*")` 会把目录也当文件，造成假孤立。
- **断链审计要排除目录**：附件文件夹可能以 `.md` 结尾（源文件名本身带 `.md`，如 `X.md.html`），`rglob("*.md")` 会把目录当笔记读出 `PermissionError`；笔记名 `X.md.md` 是保留原始标题的结果。
- **被引用的非图片附件不算"坏扩展"**：pdf/docx 是 wiz 迁移的正常产物，审计需同时收集 `![[...]]` 与普通 `[[...]]` 引用再判定孤立/坏扩展。
- **深嵌套 HTML 触发递归溢出**：某些剪藏（多层 blockquote/table 嵌套）会抛 `maximum recursion depth exceeded`，单个文件 FAIL。脚本已内置 `sys.setrecursionlimit(20000)`；若仍报错，用包装脚本提高上限重转单篇。
- **远程图片下载**需设置超时并做字节签名校验；下载失败或返回 HTML 伪图片时保留原 URL 或丢弃，避免生成坏文件。

## 附录：大批量迁移经验

- **并行运行会翻倍笔记**：上一次运行被中途停止后，残留的 python 子进程可能继续跑完剩余目录，与下一次运行并发写同一 dest，每篇生成 `X.md` + `X (2).md` 完全相同副本。症状：逐目录对账 md = 2×html。修复：确认无残留进程后清空该目标目录整体重转。
- 多源映射到同一 dest 时清单格式用 `src|abspath`；对账时注意目标可能含 pre-existing 内容或跨源同名冲突（`X (2).md` 是合法编号，不是重复）。
- `--skip-existing` 与撞名编号的交互问题见"可选开关"一节。
- **wiz 入口实测基线**（82 篇、3 个目录、13 个附件、556 张图）：全量 `--skip-remote` 约 14 秒，审计断链/孤立/坏扩展全 0；`--skip-existing` 重跑零新增、零重复。
