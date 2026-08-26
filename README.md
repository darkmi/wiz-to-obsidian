# wiz-to-obsidian

把为知笔记（WizNote）批量转换为 Obsidian 笔记，即插即用的 Claude Code skill。

支持两种转换方式：

| | 方式一：直接转换 wiz 笔记仓库（推荐） | 方式二：手工导出 html 后转换 |
|---|---|---|
| 输入 | 为知笔记数据目录（含 `index.db` 与 `.ziw`） | 从为知客户端导出的 `.html`（含 `*_files` 资源目录） |
| 前置操作 | 无，不需要打开为知客户端 | 需先在为知客户端逐批手工导出 |
| 元数据 | 自动读取数据库：真实创建时间、标签、目录、来源 URL | 从 html 文件本身提取，`created` 取文件修改时间 |
| 附件 | 自动迁移（pdf/docx/xlsx 等真实附件） | 不迁移（为知导出 html 不含附件） |
| 脚本 | `scripts/wiz2obsidian.py` | `scripts/html2obsidian.py` |

这个 skill 沉淀自一次真实的 2000+ 篇为知笔记迁移，所有坑（UTF-16 编码、表格吞图、懒加载图片、文件名撞名……）都已在脚本里处理并经过实战验证。方式二也兼容浏览器"网页另存为"的剪藏转换。

## 安装

依赖 Python 3.8+，安装三个库（Windows 用 `python`，macOS/Linux 用 `python3`）：

```bash
python -m pip install beautifulsoup4 markdownify lxml
```

作为 Claude Code skill 使用时，把本目录放入 `.claude/skills/`：

```bash
git clone https://github.com/<你的用户名>/wiz-to-obsidian
cp -r wiz-to-obsidian ~/.claude/skills/          # 全局
# 或 cp -r wiz-to-obsidian <项目>/.claude/skills/  # 仅当前项目
```

之后在 Claude Code 里直接说"把为知笔记 xxx 迁移到 vault 的 xx 文件夹"即可。

## 方式一：直接转换 wiz 笔记仓库（推荐）

不需要在为知客户端手工导出。`--wiz` 指向**账号数据目录**（即 `index.db` 所在的目录），一般在为知的安装/数据盘下：

```
C:\data\wiz\Data\user@example.com        # 结构：index.db + 若干笔记目录 + *.ziw
```

一条命令完成全部转换：

```bash
python scripts/wiz2obsidian.py --wiz "C:/data/wiz/Data/user@example.com" --dest "98.待整理/为知笔记" --vault "D:/my-vault" --skip-remote
```

工作方式：

- 从 `index.db` 读取每篇笔记的标题、目录、真实创建时间（`DT_CREATED`）、来源 URL、标签，逐篇解包 `.ziw`（本质是 zip，内含 UTF-16 的 `index.html` 与图片）
- 为知的目录结构（如 `/我的日记/`）映射为 `--dest` 下的子目录，每个目录有独立的 `attachments/`
- 回收站笔记自动排除；无标签的笔记以所在目录名兜底
- 附件自动迁移：`<笔记名>_Attachments/` 里的 pdf/docx/xlsx 等复制到笔记 attachments 下并自动补 wiki 链接

| 参数 | 说明 |
|---|---|
| `--wiz` | 为知账号数据目录（含 `index.db`），**必填** |
| `--dest` | 目标目录（vault 内相对路径），为知目录结构映射到其下，**必填** |
| `--vault` | vault 根目录，默认当前目录 |
| `--skip-remote` | 跳过远程图片下载、保留原 URL。**大批量老剪藏必用**--外链大多已失效，否则每张死图等 20s 超时。本地 `.ziw` 内的图片不受影响 |
| `--skip-existing` | 目标同名笔记已存在则跳过（断点续跑） |
| `--location` | 只转换指定为知目录。**传不带斜杠的目录名**--Git Bash 会把 `/我的日记/` 误转成 `C:/Program Files/Git/我的日记/`（MSYS 路径转换），脚本对末段名做了兜底匹配 |
| `--list` | 只列出笔记清单（标题/标签/创建时间/附件数），不转换；建议先跑一遍确认规模 |
| `--include-deleted` | 连同回收站一起转换 |

## 方式二：手工导出 html 后转换

适合只想迁移部分笔记、或为知数据目录已不可用只剩导出文件的场景。

**第一步：从为知笔记导出 html。** 在为知客户端中选中要迁移的笔记（可多选）或笔记目录，右键 -> 导出，格式选择"网页文件（html）"。每篇笔记会生成一个 `.html` 和同名 `_files` 资源目录，把它们放到同一个源目录里。

**第二步：转换。**

```bash
python scripts/html2obsidian.py --src "C:/data/wiz/写作者" --dest "98.待整理/写作者" --vault "D:/my-vault"
```

| 参数 | 说明 |
|---|---|
| `--src` | 源目录（含 `.html` 与同名 `*_files` 资源目录），只处理单层，不递归，**必填** |
| `--dest` | 目标目录（vault 内相对路径），**必填** |
| `--vault` | vault 根目录，默认当前目录 |
| `--skip-remote` | 跳过远程图片下载、保留原 URL。**大批量老剪藏必用**--外链大多已失效，否则每张死图等 20s 超时 |
| `--skip-existing` | 目标同名笔记已存在则跳过（断点续跑） |

源目录含子文件夹时需逐目录调用，递归批量转换的完整脚本（含 `_files` 目录排除、stdin 陷阱）见 [SKILL.md](SKILL.md)。

## 转换结果（两种方式相同）

```
<vault>/目标目录/
├── 笔记A.md
├── 笔记B.md
└── attachments/
    ├── 笔记A/          # 每篇笔记一个附件目录，互不干扰
    │   ├── pic1.png
    │   └── 01_pic2.png  # 撞名时自动加序号前缀
    └── 笔记B/
```

- **frontmatter**：`title` / `source` / `created` / `tags`（方式一取数据库真实创建时间与标签；方式二从 html 提取，`created` 取源文件修改时间）
- **统一 `![[wiki 嵌入]]`**：路径含空格也能正常显示，规避 Markdown 链接的兼容问题
- **图片本地化**四种来源全支持：`_files` 本地资源 / `data:base64` 内嵌 / 远程 URL 下载（带超时与签名校验，失败自动降级）/ 懒加载 `data-src`
- **布局容错**：拆开含图的老式 `<table>` 布局与微信页脚伪结构，跳过 6×4 之类占位图
- **文件名清洗**：Windows 非法字符与 wiki 链接敏感字符（`# ^ [ ] | ( )`）全部替换，中文文件名保留
- **转换后自动审计**：断链、孤立附件、空文件、图片签名不符、乱码字符、含空格链接，`断链 0 | 孤立附件 0` 即为合格

## 已知坑（都已在脚本内处理）

这里只列最有代表性的，完整清单见 [SKILL.md](SKILL.md)：

- 为知笔记的 html（手工导出与 `.ziw` 内页均如此）是 **UTF-16 编码**，必须 BOM 优先解码，否则全文乱码且图片全丢
- `.ziw` 文件名必须用数据库 `DOCUMENT_NAME` 反查，不能用标题猜（落盘文件名被清洗过，且标题可含 `@日期` 后缀）
- 图片懒加载属性在 `data-src`，不在 `src`，只看 `src` 会丢图
- markdownify 转 pipe 表格时会**整段吞掉单元格里的图片**，含图表格需拆表
- 文件名截断会让 `..._720w.jpg` 与 `..._720w_2.jpg` 撞名覆盖，需按去重后的实际文件名写盘
- 深嵌套 HTML（多层 blockquote/table）会触发 Python 递归上限，脚本已内置 `sys.setrecursionlimit(20000)`

## 依赖

- Python 3.8+
- [beautifulsoup4](https://pypi.org/project/beautifulsoup4/) / [markdownify](https://pypi.org/project/markdownify/) / [lxml](https://pypi.org/project/lxml/)（见 [requirements.txt](requirements.txt)）

## License

MIT
