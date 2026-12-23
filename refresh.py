"""刷新 TimeEcho 静态演示页：从 photo/ 生成原版页面所需的数据与缩略图。

复用 E:/demo 下的原版 TimeEcho 前端（index.html / app.js / style.css / static-bridge.js），
只把后端 Python 数据换成静态文件：data/layout.bin + *.json、thumb/*.webp、photos/*。

纯 Python 标准库 + Pillow（生成缩略图），不需要后端服务或数据库。

用法：
  python refresh.py                      # 读同级 photo/，刷新当前目录
  python refresh.py D:/其他图片目录       # 指定源目录
  python refresh.py --src D:/图 --out E:/demo
"""

from __future__ import annotations

import argparse
import base64
import calendar
import gzip
import json
import shutil
import struct
from datetime import datetime
from pathlib import Path

try:
    from PIL import Image, ImageOps
except ImportError:
    Image = None
    ImageOps = None

HERE = Path(__file__).resolve().parent
DEFAULT_SRC = HERE / "photo"
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif", ".bmp"}
THUMB_EDGE = 1024
THUMB_QUALITY = 82
REC = "<II5HIIffB5x"  # 40 字节，与 gen_album.py / app.js 一致
MAP_MAX_Z = 5         # 离线底图导出到 z5（z6 由静态桥接用 z5 父瓦片兜底）


def exif_taken(im) -> tuple[int, str, str]:
    """读 EXIF 拍摄时间/相机；缺失时返回 (0, '', '')。"""
    try:
        ex = im.getexif()
        if not ex:
            return 0, "", ""
        cam = ex.get(272)
        camera = cam.strip() if isinstance(cam, str) else ""
        raw = ex.get(36867) or ex.get(306) or ""  # DateTimeOriginal / DateTime
        if isinstance(raw, bytes):
            raw = raw.decode("ascii", "ignore")
        dt = datetime.strptime(raw.strip(), "%Y:%m:%d %H:%M:%S")
        # 用 UTC 语义存时间戳，避免前端 toISOString() 把日期偏一天
        return calendar.timegm(dt.timetuple()), dt.strftime("%Y-%m-%d %H:%M:%S"), camera
    except Exception:
        return 0, "", ""


def build(items: list[dict], out: Path) -> int:
    data = out / "data"
    thumbs = out / "thumb"
    photos = out / "photos"
    data.mkdir(parents=True, exist_ok=True)
    thumbs.mkdir(parents=True, exist_ok=True)
    photos.mkdir(parents=True, exist_ok=True)

    buf = bytearray()
    strings: dict[str, list] = {
        "names": [], "paths": [], "thumbs": [], "durations": [],
        "liveVideos": [], "cameras": [], "places": [], "geoPlaces": [],
        "albums": [], "thumb_version": "static",
    }
    exif_items = []

    for idx, it in enumerate(items):
        rel = it["rel"]
        thumb_rel = rel + ".thumb.webp"
        dst = photos / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        if (not dst.is_file() or dst.stat().st_size != it["size"]
                or int(dst.stat().st_mtime) != int(it["mtime"])):
            shutil.copy2(it["abs"], dst)

        buf += struct.pack(
            REC,
            idx, it["ts"], it["tw"], it["th"], 0, 0, 0, idx,
            min(it["size"], 0xFFFFFFFF), it["lat"], it["lon"], 0,
        )
        strings["names"].append(it["name"])
        strings["paths"].append(rel)
        strings["thumbs"].append(thumb_rel)
        strings["durations"].append(0.0)
        strings["liveVideos"].append("")
        strings["cameras"].append("")
        strings["places"].append("")
        strings["geoPlaces"].append(None)
        strings["albums"].append("")
        exif_items.append({
            "taken": it["taken"], "taken_source": "exif" if it["taken"] else "file_mtime",
            "camera": it["camera"], "width": it["width"], "height": it["height"],
            "file_type": it["ext"].lstrip(".").upper(), "ok": True,
        })

    files_data = {
        "layout.bin": bytes(buf),
        "strings.json": json.dumps(strings, ensure_ascii=False).encode("utf-8"),
        "albums.json": json.dumps(
            {"albums": [{"id": 0, "name": "", "coverId": 0, "count": 0}]}).encode("utf-8"),
        "ui.json": json.dumps(
            {"zoom_levels": [100, 80, 60], "default_zoom": 100,
             "target_row_height": 300}).encode("utf-8"),
        "videos.json": json.dumps({"version": 1, "count": 0, "items": []}).encode("utf-8"),
        "delete.json": json.dumps({"items": [], "purged": []}).encode("utf-8"),
        "cover.json": json.dumps({"albums": {}}).encode("utf-8"),
        "exif.json": json.dumps(
            {"version": 1, "count": len(exif_items), "items": exif_items},
            ensure_ascii=False).encode("utf-8"),
    }
    for name, content in files_data.items():
        (data / name).write_bytes(content)
    # file:// 直接双击打开时 fetch 读不到本地文件，用内联副本兜底（含中文词典）
    inline = {"/data/" + name: ("@B64@" + base64.b64encode(content).decode("ascii")
                               if name.endswith(".bin") else content.decode("utf-8"))
              for name, content in files_data.items()}
    zh_path = out / "i18n" / "zh.json"
    if zh_path.is_file():
        inline["/i18n/zh.json"] = zh_path.read_text(encoding="utf-8")
    (out / "data-inline.js").write_text(
        "window.TE_STATIC_DATA=" + json.dumps(inline, ensure_ascii=False) + ";\n",
        encoding="utf-8")

    used_photos = {it["rel"].lower() for it in items}
    used_thumbs = {(it["rel"] + ".thumb.webp").lower() for it in items}
    removed = 0
    for folder, used in ((photos, used_photos), (thumbs, used_thumbs)):
        for p in folder.rglob("*"):
            if p.is_file() and p.name.lower() not in used:
                p.unlink()
                removed += 1
        for d in sorted((x for x in folder.rglob("*") if x.is_dir()), reverse=True):
            if not any(d.iterdir()):
                d.rmdir()
    return removed


def _varints(buf: bytes):
    pos = 0
    n = len(buf)
    while pos < n:
        value = 0
        shift = 0
        while True:
            c = buf[pos]
            pos += 1
            value |= (c & 127) << shift
            shift += 7
            if c < 128:
                break
        yield value


def _zxy_to_tile_id(z: int, x: int, y: int) -> int:
    """PMTiles v3 的 Hilbert 曲线编号（与 vendor/pmtiles.js 一致）。"""
    n = ((1 << z) * (1 << z) - 1) // 3
    a, b = x, y
    s = 1 << (z - 1)
    while s > 0:
        f = a & s
        h = b & s
        n += ((3 * f) ^ h) * s
        if h == 0:
            if f:
                a, b = s - 1 - b, s - 1 - a
            else:
                a, b = b, a
        s >>= 1
    return n


def extract_map_tiles(out: Path) -> int:
    """从 map.pmtiles 导出 z1–z5 的 jpg 瓦片到 maps/{z}/{x}/{y}.jpg。

    静态演示不依赖 HTTP Range 与 pmtiles.js，普通静态服务器 / file:// 都能显示底图。
    """
    src = out / "map.pmtiles"
    if not src.is_file():
        src = HERE / "map.pmtiles"
    if not src.is_file():
        return 0
    raw = src.read_bytes()
    if raw[:7] != b"PMTiles" or raw[7] != 3:
        print("[警告] map.pmtiles 不是 v3 格式，跳过底图瓦片导出")
        return 0

    def u64(off: int) -> int:
        lo, hi = struct.unpack_from("<II", raw, off)
        return lo + (hi << 32)

    root_off, root_len = u64(8), u64(16)
    tile_off = u64(56)
    internal_comp, tile_comp, tile_type = raw[97], raw[98], raw[99]
    if tile_type != 3:
        print(f"[警告] map.pmtiles 瓦片类型 {tile_type} 不是 JPEG，跳过导出")
        return 0
    root = raw[root_off:root_off + root_len]
    if internal_comp == 2:
        root = gzip.decompress(root)
    elif internal_comp != 1:
        print(f"[警告] map.pmtiles 目录压缩方式 {internal_comp} 不支持")
        return 0

    vals = list(_varints(root))
    count = vals[0]
    ids, runs, lens, offs = [], [], [], []
    cur = 0
    for v in vals[1:1 + count]:
        cur += v
        ids.append(cur)
    runs = vals[1 + count:1 + 2 * count]
    lens = vals[1 + 2 * count:1 + 3 * count]
    offs = vals[1 + 3 * count:1 + 4 * count]

    wanted = {}
    for z in range(1, MAP_MAX_Z + 1):
        for x in range(1 << z):
            for y in range(1 << z):
                wanted[_zxy_to_tile_id(z, x, y)] = (z, x, y)

    maps = out / "maps"
    maps.mkdir(parents=True, exist_ok=True)
    used = set()
    prev = 0
    for i, tid in enumerate(ids):
        length = lens[i]
        offset = (offs[i] - 1) if offs[i] else prev
        prev = offset + length
        targets = [wanted[t] for t in range(tid, tid + runs[i]) if t in wanted]
        if not targets:
            continue
        chunk = raw[tile_off + offset:tile_off + offset + length]
        if tile_comp == 2:
            chunk = gzip.decompress(chunk)
        elif tile_comp != 1:
            continue
        for z, x, y in targets:
            rel = f"{z}/{x}/{y}.jpg"
            dst = maps / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(chunk)
            used.add(rel.lower())

    removed = 0
    for p in maps.rglob("*"):
        if p.is_file() and p.relative_to(maps).as_posix().lower() not in used:
            p.unlink()
            removed += 1
    for d in sorted((x for x in maps.rglob("*") if x.is_dir()), reverse=True):
        if not any(d.iterdir()):
            d.rmdir()
    return len(used) - removed


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="刷新 TimeEcho 静态演示数据（缩略图 + 数量）")
    ap.add_argument("src_pos", nargs="?", default="", help="图片源目录（默认脚本同级 photo/）")
    ap.add_argument("--src", default="", help="图片源目录（与位置参数二选一）")
    ap.add_argument("--out", default=str(HERE), help="页面所在目录（默认脚本所在目录）")
    args = ap.parse_args(argv)

    src = Path(args.src or args.src_pos or DEFAULT_SRC).expanduser().resolve()
    out = Path(args.out).expanduser().resolve()
    if not src.is_dir():
        print(f"[错误] 源目录不存在：{src}")
        return 2
    if Image is None:
        print("[错误] 生成缩略图需要 Pillow：pip install pillow")
        return 2

    files = sorted((p for p in src.rglob("*")
                    if p.is_file() and p.suffix.lower() in IMAGE_EXTS),
                   key=lambda p: p.name.lower())
    items = []
    used = set()
    for p in files:
        rel = p.relative_to(src).as_posix()
        name = rel
        n = 2
        while name.lower() in used:
            name = f"{p.stem}_{n}{p.suffix}"
            n += 1
        used.add(name.lower())
        with Image.open(p) as im:
            ex_ts, taken, camera = exif_taken(im)
            width, height = im.size
            thumb = ImageOps.exif_transpose(im)
            thumb.thumbnail((THUMB_EDGE, THUMB_EDGE), Image.Resampling.LANCZOS)
            tw, th = thumb.size
            tpath = out / "thumb" / (name + ".thumb.webp")
            tpath.parent.mkdir(parents=True, exist_ok=True)
            thumb.convert("RGB").save(tpath, "WEBP", quality=THUMB_QUALITY)
        st = p.stat()
        items.append({
            "abs": p, "rel": name, "name": p.name, "ext": p.suffix,
            "size": st.st_size, "mtime": st.st_mtime, "ts": ex_ts or int(st.st_mtime),
            "taken": taken, "camera": camera,
            "width": width, "height": height,
            "tw": min(tw, 65535), "th": min(th, 65535),
            "lat": 0.0, "lon": 0.0,
        })

    # 按时间倒序，与原版 layout.bin 一致（最新在前）
    items.sort(key=lambda x: (-x["ts"], x["rel"].lower()))
    removed = build(items, out)
    tiles = extract_map_tiles(out)
    print(f"源目录：{src}")
    print(f"页面目录：{out}")
    print(f"已同步 {len(items)} 张图片" + (f"，清理 {removed} 个旧文件" if removed else ""))
    print(f"已生成 data/layout.bin + 7 个静态 JSON，缩略图 {len(items)} 张")
    if tiles:
        print(f"已导出离线地图瓦片 z1–z{MAP_MAX_Z} 共 {tiles} 张")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
