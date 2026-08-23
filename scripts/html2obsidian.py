#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
网页(HTML) -> Obsidian 笔记 转换器
====================================
把浏览器/为知笔记等保存下来的 .html 网页（连同 *_files 资源目录）
批量转换为 Obsidian Markdown 笔记：正文转 Markdown、图片本地化、统一 wiki 嵌入。

用法:
    python3 html2obsidian.py --src "C:/data/wiz/写作者" --dest "98.待整理/写作者" --vault "."

沉淀自实际踩坑的关键点:
- 编码自动识别: UTF-16 BOM(为知笔记导出) -> UTF-8-sig -> GB18030 -> UTF-8 兜底。
- 图片处理: 本地 _files 相对路径 / data:base64 / 远程 URL 下载 / 懒加载(data-src)。
- 输出统一用 ![[...]] wiki 嵌入，规避 Markdown 链接路径含空格导致图片不显示。
- 文件名清洗 Windows 非法字符与 wiki 链接敏感字符(# ^ [ ] |)。
- frontmatter: title / source / created / tags。
"""
import argparse
import base64
import hashlib
import json
import re
import shutil
import sys

# 深嵌套 HTML(如 Wiz 剪藏的多层 blockquote/table)会触发 markdownify 递归,
# 默认 1000 不够, 已两次踩中 "maximum recursion depth exceeded"
sys.setrecursionlimit(20000)
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path

try:
    from bs4 import BeautifulSoup
    import markdownify
    import lxml  # noqa: F401  (BeautifulSoup 的解析器后端)
except ImportError:
    sys.stderr.write(
        "缺少依赖。请先安装:\n"
        "    python -m pip install beautifulsoup4 markdownify lxml\n"
    )
    sys.exit(2)

ILLEGAL = re.compile(r'[\\/:*?"<>|#^\[\]()\r\n\t]')
SIGS = [(".png", b"\x89PNG"), (".jpg", b"\xff\xd8\xff"), (".jpeg", b"\xff\xd8\xff"),
        (".gif", b"GIF8"), (".webp", b"RIFF"), (".bmp", b"BM")]

# 运行时开关(由命令行参数设置, 默认关闭以保持既有行为)
FLAGS = argparse.Namespace(skip_remote=False, skip_existing=False)


def decode_html(raw: bytes) -> str:
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16")
    for enc in ("utf-8-sig", "gb18030"):
        try:
            return raw.decode(enc)
        except (UnicodeDecodeError, UnicodeError):
            continue
    return raw.decode("utf-8", "replace")


def sanitize(name: str, maxlen: int = 80) -> str:
    # 网页标题常见不可见字符归一化：NBSP 转空格，零宽/双向控制符删除
    name = (name.replace("\xa0", " ").replace("​", "")
                .replace("‎", "").replace("‏", ""))
    name = ILLEGAL.sub("_", name).strip().strip(". ")
    return name[:maxlen] or "untitled"


def guess_ext(blob: bytes, url: str = "") -> str:
    # 优先按内容签名判断（避免 webp 内容被 .png URL 误标）
    if b"<svg" in blob[:600].lower():
        return ".svg"
    if blob[:8] == b"\x89PNG\r\n\x1a\n":
        return ".png"
    if blob[:3] == b"\xff\xd8\xff":
        return ".jpg"
    if blob[:4] == b"GIF8":
        return ".gif"
    if blob[:4] == b"RIFF" and b"WEBP" in blob[:16]:
        return ".webp"
    if blob[:2] == b"BM":
        return ".bmp"
    p = urllib.parse.urlparse(url).path.lower()
    for e in (".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".bmp"):
        if p.endswith(e):
            return e
    return ".img"


def looks_like_html(blob: bytes) -> bool:
    head = blob[:400].lstrip().lower()
    return head.startswith(b"<!doctype") or head.startswith(b"<html") or b"<head" in blob[:2000]


def is_spacer(img) -> bool:
    """识别表格布局里的占位/装饰图(极小尺寸), 不值得本地化."""
    try:
        w = int(img.get("width") or 0)
        h = int(img.get("height") or 0)
    except (ValueError, TypeError):
        return False
    if w and h:
        return (w < 50 and h < 50) or h < 25
    return False


def fetch(url: str, timeout: int = 20) -> bytes | None:
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read()
    except Exception:
        return None


def extract_meta(soup: BeautifulSoup, fallback_title: str):
    title = None
    if soup.title and soup.title.get_text(strip=True):
        title = soup.title.get_text(strip=True)
    og = soup.find("meta", attrs={"property": "og:title"})
    if og and og.get("content"):
        title = str(og["content"]).strip() or title
    if not title:
        title = fallback_title

    source = None
    for sel, attr in ((("meta", {"property": "og:url"}), "content"),
                      (("meta", {"name": "twitter:url"}), "content"),
                      (("link", {"rel": "canonical"}), "href")):
        tag = soup.find(*sel)
        if tag and tag.get(attr):
            source = tag[attr]
            break
    return title, source


def convert(html_path: Path, src_root: Path, dest_dir: Path, vault_root: Path, report: list,
            meta: dict | None = None):
    """转换单个 html。

    meta: 上游(如 wiz2obsidian)提供的元数据覆盖, 可含
        title / source / created / tags / attachments(附件 Path 列表)。
    返回写出的笔记路径(被 skip-existing 跳过时返回 None)。
    """
    raw = html_path.read_bytes()
    html = decode_html(raw)
    soup = BeautifulSoup(html, "lxml")

    title, source = extract_meta(soup, html_path.stem)
    # wiz 数据库里的标题/来源比 html 里扒出来的更可靠
    if meta and meta.get("title"):
        title = str(meta["title"])
    if meta and meta.get("source"):
        source = str(meta["source"])

    # 去尾部 " - 站点名"(仅对从 html 提取的标题; 用户命名的标题不动)
    base = title
    if not (meta and meta.get("title")) and " - " in title and len(title) > 40:
        base = re.sub(r"\s*-\s*[^-]*$", "", title)
    base_stem = sanitize(base) or sanitize(html_path.stem)

    if FLAGS.skip_existing and (dest_dir / f"{base_stem}.md").exists():
        return None

    note_path = dest_dir / f"{base_stem}.md"
    n = 2
    while note_path.exists():
        note_path = dest_dir / f"{base_stem} ({n}).md"
        n += 1

    att_root = dest_dir / "attachments"
    note_dir = att_root / sanitize(base_stem)
    dest_rel = dest_dir.relative_to(vault_root).as_posix()

    counter = {}
    saved = {}

    def rel_path(fname: str) -> str:
        c = counter.get(fname, 0)
        counter[fname] = c + 1
        fn = f"{c:02d}_{fname}" if c else fname
        return f"attachments/{note_dir.name}/{fn}"

    res_dirs = [src_root / (html_path.stem + "_files"), src_root / "images", src_root]

    def resolve_local(src: str):
        for rd in res_dirs:
            p = rd / src
            if p.exists() and p.is_file():
                return p
        return None

    # 去除脚本/样式
    for tag in soup.find_all(["script", "style", "noscript"]):
        tag.decompose()

    img_count = 0
    remote_kept = 0

    for img in soup.find_all("img"):
        if is_spacer(img):
            img.decompose()
            continue
        src = None
        for attr in ("src", "data-src", "data-original", "data-actualsrc", "data-lazy-src"):
            v = img.get(attr)
            if v and not v.startswith("data:"):
                src = str(v).strip()
                break
        if not src:
            data = img.get("src") or img.get("data-src")
            m = re.match(r"data:image/\w+;base64,(.*)", str(data or ""), re.S)
            if m:
                try:
                    blob = base64.b64decode(m.group(1))
                except Exception:
                    img.decompose()
                    continue
                fname = hashlib.md5(blob).hexdigest()[:12] + guess_ext(blob)
                rel = rel_path(fname)
                note_dir.mkdir(parents=True, exist_ok=True)
                (note_dir / Path(rel).name).write_bytes(blob)
                img["src"] = rel
                img_count += 1
            else:
                img.decompose()
            continue

        if src in saved:
            img["src"] = saved[src]
            continue

        if src.startswith(("http://", "https://", "//")):
            url = src if src.startswith("http") else "https:" + src
            if FLAGS.skip_remote:
                # 跳过远程下载，保留原 URL
                saved[src] = img["src"] = src
                remote_kept += 1
                continue
            blob = fetch(url)
            if blob and len(blob) > 800 and not looks_like_html(blob):
                urlpath = urllib.parse.urlparse(url).path.split("/")[-1]
                fname = sanitize(Path(urlpath).stem or "image", 40) + guess_ext(blob, url)
                rel = rel_path(fname)
                note_dir.mkdir(parents=True, exist_ok=True)
                (note_dir / Path(rel).name).write_bytes(blob)
                saved[src] = img["src"] = rel
                img_count += 1
            else:
                # 下载失败/内容为 HTML 伪图片 -> 丢弃该 img，避免生成坏文件
                img.decompose()
            continue

        clean = urllib.parse.unquote(src.split("?")[0]).lstrip("./")
        local = resolve_local(clean)
        if local is None:
            cand = src_root / (html_path.stem + "_files") / Path(clean).name
            local = cand if cand.exists() else None
        if local is None:
            saved[src] = src
            img["src"] = src
            continue

        try:
            blob = local.read_bytes()
        except OSError:
            img.decompose()
            continue
        if len(blob) < 100 or local.suffix.lower() in (".html", ".htm"):
            img.decompose()
            continue
        fname = sanitize(local.stem, 40) + (local.suffix.lower() or guess_ext(blob))
        rel = rel_path(fname)
        note_dir.mkdir(parents=True, exist_ok=True)
        # 必须写 rel 指向的实际文件名：两幅不同源图截断同名时 fname 相同，
        # 若写 fname 会让第二幅覆盖第一幅，且 rel 带 01_ 前缀的文件不存在 -> 断链
        (note_dir / Path(rel).name).write_bytes(blob)
        saved[src] = img["src"] = rel
        img_count += 1

    # 只保留 src/alt
    for img in soup.find_all("img"):
        for attr in list(img.attrs):
            if attr not in ("src", "alt"):
                del img[attr]

    # markdownify 会把 <table> 转成 pipe 表格并丢弃单元格内的 <img>。
    # 对含图片的表格做"拆表"：把单元格内容摊平成普通块级内容，保住图片。
    for table in soup.find_all("table"):
        if not table.find("img"):
            continue
        for cell in table.find_all(["td", "th"]):
            cell.append(soup.new_tag("br"))
        for tag in table.find_all(["table", "tbody", "thead", "tfoot", "tr",
                                    "td", "th", "colgroup", "col", "caption"]):
            tag.unwrap()

    # 标题 / <pre> / <code> 里若含图片或块级元素，是网页布局伪结构
    # （真实标题只含行内文字、真实代码块不含图），拆开以免内容被吞掉。
    _LAYOUT = ["img", "pre", "code", "table", "blockquote", "fieldset",
               "section", "p", "div", "ul", "ol", "figure"]
    for tag in soup.find_all(["h1", "h2", "h3", "h4", "h5", "h6", "pre", "code"]):
        if tag.find(_LAYOUT):
            tag.unwrap()

    body = soup.body if soup.body and soup.body.get_text(strip=True) else soup
    md = markdownify.markdownify(str(body), heading_style="ATX", bullets="-")
    md = re.sub(r"\n{3,}", "\n\n", md)
    md = md.replace("](//", "](https://")
    # HTML 里的 &nbsp;（代码缩进等）转成普通空格，避免复制代码出现 NBSP
    md = md.replace("\xa0", " ")
    # 去掉代码块工具条残留的锚点链接，如 [view plain](# "view plain")、[vote 1](# "vote 1")
    md = re.sub(r"\[[^\]]*\]\(#[^\s\)]*\s*\"[^\"]*\"\)", "", md)
    # 去掉 markdownify 把代码里 operator[](...) 误解析出的空文本链接
    md = re.sub(r"(?<!\!)\[\]\([^)]*\)", "", md)

    # 去除正文首行与标题重复的纯文本标题
    t_norm = re.sub(r"\s+", " ", title).strip()
    md = md.lstrip("\n")
    md_lines = md.split("\n")
    if md_lines:
        first = re.sub(r"\s+", " ", re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", md_lines[0])).strip("#*_ \t").strip()
        if first and first == t_norm:
            md = "\n".join(md_lines[1:]).lstrip("\n")

    # Markdown 图片 -> wiki 嵌入
    pat = re.compile(r"!\[([^\]]*)\]\((attachments/[^)]+?)\)")
    md = pat.sub(lambda m: f"![[{dest_rel}/{m.group(2)}]]", md)

    # 去掉源文件里本就损坏的字节（解码失败的 emoji 等），避免输出 �
    title = title.replace("\xa0", " ").replace("�", "")
    md = md.replace("�", "")

    fm = [
        "---",
        f'title: "{title.replace(chr(34), "")}"',
    ]
    if source:
        fm.append(f"source: {source}")
    # created: 上游给定(如 wiz 数据库 DT_CREATED) > 源 html 修改时间 > 当天
    if meta and meta.get("created"):
        created = str(meta["created"])
    else:
        try:
            created = date.fromtimestamp(html_path.stat().st_mtime).isoformat()
        except OSError:
            created = date.today().isoformat()
    tag_list = (meta and meta.get("tags")) or ["网页剪藏"]
    fm += ["created: " + created, "tags:"] + [f"  - {t}" for t in tag_list] + ["---"]

    # wiz 附件(pdf/docx 等真实文件)复制到本篇 attachments 下, 正文末尾补 wiki 链接
    att_md = []
    if meta and meta.get("attachments"):
        note_dir.mkdir(parents=True, exist_ok=True)
        for src_file in meta["attachments"]:
            fname = sanitize(src_file.stem, 60) + (src_file.suffix or ".bin")
            target = note_dir / fname
            n = 2
            while target.exists():
                target = note_dir / f"{target.stem} ({n}){src_file.suffix}"
                n += 1
            shutil.copy2(src_file, target)
            link = f"{dest_rel}/attachments/{note_dir.name}/{target.name}"
            # Obsidian 可内嵌的类型用 ![[...]]; docx/xlsx 等用普通 wiki 链接
            if target.suffix.lower() in (".pdf", ".mp4", ".mp3"):
                att_md.append(f"![[{link}]]")
            else:
                att_md.append(f"[[{link}|{target.name}]]")
        md = md.rstrip() + "\n\n## 附件\n\n" + "\n".join(att_md) + "\n"

    # 标题已存于 frontmatter title 字段，正文不再重复注入 "# 标题"
    note_path.write_text("\n".join(fm) + "\n\n" + md.strip() + "\n",
                         encoding="utf-8")
    report.append({"note": str(note_path.relative_to(vault_root)), "title": title,
                   "images": img_count, "remote_kept": remote_kept, "source": source,
                   "attachments": len(att_md)})
    return note_path


def audit(vault_root: Path, dest_dir: Path):
    att = dest_dir / "attachments"
    notes = list(dest_dir.glob("*.md"))
    issues = []

    # 1. 断链
    broken = embeds = 0
    ref_set = set()
    for note in notes:
        text = note.read_text(encoding="utf-8")
        for m in re.findall(r"!\[\[([^|\]]+)(?:\|[^\]]*)?\]\]", text):
            embeds += 1
            ref_set.add(m.strip().replace("\\", "/"))
            if not (vault_root / m.strip()).exists():
                broken += 1
                issues.append(f"断链: {note.name} -> {m}")
        # 附件的普通 wiki 链接 [[...]] 也算被引用, 避免误报孤立
        for m in re.findall(r"(?<!\!)\[\[([^|\]]+)(?:\|[^\]]*)?\]\]", text):
            ref_set.add(m.strip().replace("\\", "/"))
    # 2. 孤立附件
    rel = dest_dir.relative_to(vault_root).as_posix()
    orphans = [f for f in att.rglob("*.*")
               if f.is_file() and f"{rel}/attachments/{f.parent.name}/{f.name}" not in ref_set]
    # 3. 附件完整性
    empty = bad_ext = bad_sig = 0
    for f in att.rglob("*"):
        if not f.is_file():
            continue
        b = f.read_bytes()
        if not b:
            empty += 1
            continue
        ext = f.suffix.lower()
        if ext not in (".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".bmp"):
            # 非图片且未被笔记引用才算异常; 被引用的 pdf/docx 是正常附件
            frel = f"{rel}/attachments/{f.parent.name}/{f.name}"
            if frel not in ref_set:
                bad_ext += 1
        elif ext != ".svg" and not any(ext == e and b.startswith(s) for e, s in SIGS):
            bad_sig += 1
    # 4. 乱码
    rchars = sum(n.read_text(encoding="utf-8").count("\ufffd") for n in notes)
    # 5. 含空格的 markdown 链接
    sp = sum(1 for n in notes for m in re.findall(r"(?<!\!)\[[^\]]*\]\(([^)]+)\)",
             n.read_text(encoding="utf-8")) if " " in m and not m.startswith("http"))

    print(f"\n=== 审计: {dest_dir.relative_to(vault_root).as_posix()} ===")
    print(f"笔记 {len(notes)} 篇 | wiki 嵌入 {embeds} 处 | 断链 {broken} | 孤立附件 {len(orphans)}")
    print(f"附件: 空 {empty} | 坏扩展 {bad_ext} | 签名不符 {bad_sig} | 乱码字符 {rchars} | 空格链接 {sp}")
    for i in issues[:20]:
        print("  *", i)
    return len(issues) == 0 and broken == 0 and len(orphans) == 0


def main():
    ap = argparse.ArgumentParser(description="网页 HTML -> Obsidian 笔记转换")
    ap.add_argument("--src", required=True, help="源目录(含 .html 与 *_files)")
    ap.add_argument("--dest", required=True, help="目标目录(vault 相对路径)")
    ap.add_argument("--vault", default=".", help="vault 根目录, 默认当前目录")
    ap.add_argument("--skip-remote", action="store_true", help="跳过远程图片下载, 保留原 URL")
    ap.add_argument("--skip-existing", action="store_true", help="目标笔记已存在则跳过(断点续跑)")
    args = ap.parse_args()

    FLAGS.skip_remote = args.skip_remote
    FLAGS.skip_existing = args.skip_existing

    vault_root = Path(args.vault).resolve()
    src_root = Path(args.src)
    dest_dir = vault_root / args.dest
    dest_dir.mkdir(parents=True, exist_ok=True)

    files = sorted(src_root.glob("*.html"))
    if not files:
        print("未找到 .html 文件:", src_root)
        sys.exit(1)

    report = []
    for i, f in enumerate(files, 1):
        try:
            convert(f, src_root, dest_dir, vault_root, report)
            print(f"[{i}/{len(files)}] OK  {f.name}")
        except Exception as e:
            print(f"[{i}/{len(files)}] FAIL {f.name}: {e}")
            report.append({"note": f.name, "error": str(e)})

    imgs = sum(x.get("images", 0) for x in report)
    print(f"\n完成 {len(report)} 个文件, 本地化图片 {imgs} 张")
    audit(vault_root, dest_dir)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
