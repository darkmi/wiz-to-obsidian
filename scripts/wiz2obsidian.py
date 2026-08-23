#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
为知笔记(.ziw) -> Obsidian 笔记 转换器
====================================
直接读取为知笔记本地数据目录(index.db + *.ziw), 无需先在客户端手工导出 html。

用法:
    python wiz2obsidian.py --wiz "C:/data/wiz/Data/darkmi@126.com" \
        --dest "98.待整理/为知笔记" --vault "D:/my-vault"

流程:
    1. 把 index.db(连同 wal/shm)复制到临时目录再读, 避免碰触在用的库;
       从 WIZ_DOCUMENT 拿到每篇笔记的标题/目录/创建时间/来源URL/标签。
    2. 逐篇解压 <location>/<DOCUMENT_NAME>.ziw 到临时目录(index.html + index_files/),
       复用 html2obsidian.convert() 完成转 Markdown/图片本地化。
    3. 附件目录 <ziw名>_Attachments 里的真实文件(pdf/docx/xmind...)复制到
       笔记 attachments 下, 正文末尾自动补 wiki 链接。
    4. 按为知目录结构映射到 dest 子目录, 逐目录审计断链/孤立附件。

沉淀自实际踩坑的关键点:
- .ziw 本质是 zip; 内部 index.html 是 UTF-16 编码(html2obsidian 的 BOM 识别可解)。
- .ziw 文件名必须用 WIZ_DOCUMENT.DOCUMENT_NAME 反查(标题在落盘时被清洗过,
  如 "取模（余）%" -> "取模（余）-", 且标题里可含 "@" 日期后缀, 不能靠标题猜文件名)。
- created 用 DB 的 DT_CREATED(真实创建时间); DT_MODIFIED 可能被同步刷成同一时间, 不可用。
- 回收站: 既排除 location 含 "Deleted Items" 的笔记, 也排除 WIZ_DELETED_GUID 里的。
"""
import argparse
import shutil
import sqlite3
import sys
import tempfile
import zipfile
from pathlib import Path

sys.setrecursionlimit(20000)
sys.path.insert(0, str(Path(__file__).resolve().parent))
import html2obsidian as h2o  # noqa: E402

DELETED_LOCATION = "Deleted Items"


def open_db_copy(wiz_root: Path):
    """复制 index.db(+wal/shm) 到临时目录再打开。

    为知可能仍在运行/库带 WAL, 直接只读打开易失败; 复制后 sqlite 会自动
    checkpoint wal, 拿到完整数据且完全不碰原库。
    """
    tmp = Path(tempfile.mkdtemp(prefix="wizdb_"))
    for suffix in ("", "-wal", "-shm"):
        src = wiz_root / ("index.db" + suffix)
        if src.exists():
            shutil.copy2(src, tmp / src.name)
    return sqlite3.connect(str(tmp / "index.db")), tmp


def load_documents(con: sqlite3.Connection, include_deleted: bool = False) -> list:
    deleted = set()
    if not include_deleted:
        try:
            deleted = {r[0] for r in con.execute("SELECT DOCUMENT_GUID FROM WIZ_DELETED_GUID")}
        except sqlite3.OperationalError:
            pass

    tags = {}
    try:
        for guid, name in con.execute(
                "SELECT dt.DOCUMENT_GUID, t.TAG_NAME FROM WIZ_DOCUMENT_TAG dt "
                "JOIN WIZ_TAG t ON t.TAG_GUID = dt.TAG_GUID"):
            tags.setdefault(guid, []).append(name)
    except sqlite3.OperationalError:
        pass

    docs = []
    for guid, title, name, location, created, _modified, url in con.execute(
            "SELECT DOCUMENT_GUID, DOCUMENT_TITLE, DOCUMENT_NAME, DOCUMENT_LOCATION, "
            "DT_CREATED, DT_MODIFIED, DOCUMENT_URL FROM WIZ_DOCUMENT"):
        if guid in deleted or DELETED_LOCATION in (location or ""):
            continue
        docs.append({"guid": guid, "title": title or "", "name": name,
                     "location": (location or "/").strip("/"),
                     "created": created, "url": url, "tags": tags.get(guid, [])})
    return docs


def location_matches(doc_loc: str, want: str) -> bool:
    want = want.replace("\\", "/").strip("/")
    if doc_loc == want:
        return True
    # Git Bash 会把 "/我的日记/" 误转成 "C:/Program Files/Git/我的日记/",
    # 取末段兜底匹配(因此传 "我的日记" 或 "/我的日记/" 均可)
    wlast = want.split("/")[-1] if want else ""
    return bool(wlast) and doc_loc.split("/")[-1] == wlast


def find_attachments(wiz_root: Path, doc: dict) -> list:
    """附件实体文件在 <location>/<ziw名>_Attachments/ 下, 数据库里只有文件名清单。"""
    att_dir = wiz_root / doc["location"] / (Path(doc["name"]).stem + "_Attachments")
    if not att_dir.is_dir():
        return []
    return sorted(p for p in att_dir.iterdir() if p.is_file())


def convert_doc(wiz_root: Path, doc: dict, vault_root: Path, dest_base: str, report: list):
    ziw = wiz_root / doc["location"] / doc["name"]
    if not ziw.exists():
        report.append({"note": doc["name"], "error": "ziw 文件不存在"})
        return False

    dest_dir = vault_root / dest_base / doc["location"]
    dest_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="wiznote_") as td:
        work = Path(td) / "src"
        work.mkdir()
        with zipfile.ZipFile(ziw) as z:
            z.extractall(work)
        html = work / "index.html"
        if not html.exists():
            report.append({"note": doc["name"], "error": "ziw 内无 index.html"})
            return False

        # 无标签时以所在目录名兜底, 保留笔记的分组信息
        tag_list = doc["tags"] or [doc["location"].split("/")[-1] or "为知笔记"]
        meta = {"title": doc["title"], "source": doc["url"],
                "created": doc["created"], "tags": tag_list,
                "attachments": find_attachments(wiz_root, doc)}
        try:
            h2o.convert(html, work, dest_dir, vault_root, report, meta=meta)
            return True
        except Exception as e:
            report.append({"note": doc["name"], "error": str(e)})
            return False


def main():
    ap = argparse.ArgumentParser(description="为知笔记数据目录 -> Obsidian 笔记转换")
    ap.add_argument("--wiz", required=True,
                    help="为知笔记数据目录(含 index.db, 如 C:/data/wiz/Data/darkmi@126.com)")
    ap.add_argument("--dest", required=True, help="目标目录(vault 相对路径, 为知目录结构映射到其下)")
    ap.add_argument("--vault", default=".", help="vault 根目录, 默认当前目录")
    ap.add_argument("--location", default=None,
                    help="只转换指定为知目录(如 /我的日记/), 默认全部")
    ap.add_argument("--list", action="store_true", help="只列出笔记清单, 不转换")
    ap.add_argument("--skip-remote", action="store_true",
                    help="跳过远程图片下载(保留原 URL), 老剪藏大批量必用")
    ap.add_argument("--skip-existing", action="store_true", help="目标同名笔记已存在则跳过(断点续跑)")
    ap.add_argument("--include-deleted", action="store_true", help="连同回收站一起转换")
    args = ap.parse_args()

    h2o.FLAGS.skip_remote = args.skip_remote
    h2o.FLAGS.skip_existing = args.skip_existing

    wiz_root = Path(args.wiz)
    if not (wiz_root / "index.db").exists():
        sys.exit(f"未找到 {wiz_root / 'index.db'}, --wiz 应指向账号数据目录(如 .../Data/xxx@126.com)")

    con, db_tmp = open_db_copy(wiz_root)
    try:
        docs = load_documents(con, include_deleted=args.include_deleted)
    finally:
        con.close()
        shutil.rmtree(db_tmp, ignore_errors=True)

    if args.location:
        docs = [d for d in docs if location_matches(d["location"], args.location)]
    docs.sort(key=lambda d: (d["location"], d["title"]))

    if args.list:
        print(f"共 {len(docs)} 篇笔记:")
        for d in docs:
            att = find_attachments(wiz_root, d)
            tag = ",".join(d["tags"]) or "-"
            print(f"  [{d['location']}] {d['title']}  tags:{tag}  "
                  f"created:{d['created']}  附件:{len(att)}")
        return

    vault_root = Path(args.vault).resolve()
    report = []
    ok = 0
    for i, d in enumerate(docs, 1):
        if convert_doc(wiz_root, d, vault_root, args.dest, report):
            ok += 1
            print(f"[{i}/{len(docs)}] OK  [{d['location']}] {d['title']}")
        else:
            print(f"[{i}/{len(docs)}] FAIL [{d['location']}] {d['title']}")

    imgs = sum(x.get("images", 0) for x in report)
    atts = sum(x.get("attachments", 0) for x in report)
    fails = [x for x in report if x.get("error")]
    print(f"\n完成 {ok}/{len(docs)} 篇, 本地化图片 {imgs} 张, 附件 {atts} 个")
    for f in fails:
        print("  * FAIL:", f["note"], "-", f["error"])

    # 逐为知目录审计(每个目录有自己的 attachments/, audit 以单目录为粒度)
    for loc in sorted({d["location"] for d in docs}):
        dest_dir = vault_root / args.dest / loc
        if dest_dir.is_dir():
            h2o.audit(vault_root, dest_dir)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
