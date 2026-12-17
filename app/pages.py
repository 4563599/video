"""把结果写成网页或 Markdown；软件更新后，把以前的网页也换成新的样子。"""
import csv
import itertools
import json
import os
import re
import shutil
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / "结果"
PLACE = "/*DATA*/null"
DATA = re.compile(r"^const data = (\{.*\});$", re.M)
KINDS = ("html", "md")
# Markdown 里的图片：隐藏、大图（原图）、中图和小图（最长边的像素）
PICTURES = {"hide": None, "big": None, "middle": 640, "small": 360}
# 上面几种写法都认得，换设置时只改图片，笔记里自己加的内容不动
PICTURE = re.compile(r"(?:\[!\[|!\[|\[查看 )([\d:]+) 的画面\](?:\(images/(?:middle|small)/[^/()]+\)\])?\((images/[^/()]+)\)")


def template():
    return (Path(__file__).parent / "viewer.html").read_text("utf-8")


def result_file(folder, kind):
    """Markdown 用视频的名字，放进笔记软件里才分得清。"""
    return Path(folder) / ("index.html" if kind == "html" else f"{Path(folder).name}.md")


def finished(folder):
    """有网页或 Markdown，就说明这个视频提取完了。"""
    return any(result_file(folder, kind).exists() for kind in KINDS)


def save(folder, data, kinds, picture="big"):
    for kind in kinds:
        if kind == "html":
            payload = json.dumps(data, ensure_ascii=False).replace("<", "\\u003c")
            text = template().replace(PLACE, payload)
        else:
            shrink(folder, {item["image"] for item in data["items"]}, picture)
            text = markdown(data, picture)
        result_file(folder, kind).write_text(text, "utf-8", newline="\n")
        if kind == "md":
            drop_shrunk(folder, picture)


def load(folder):
    """读出以前的结果：有网页就从网页里读，没有就从表格里读。"""
    page = result_file(folder, "html")
    if page.exists():
        return json.loads(DATA.search(page.read_text("utf-8"))[1])
    table = Path(folder) / "文字表格.csv"
    with open(table, newline="", encoding="utf-8-sig") as f:
        items = [{"time": row["开始"], "text": row["文字"], "image": row["图片"],
                  "code": row["画面里的代码"], "screen": row["画面里的其他文字"]} for row in csv.DictReader(f)]
    if not items:
        raise ValueError("表格是空的")
    made = datetime.fromtimestamp(table.stat().st_mtime).strftime("%Y-%m-%d %H:%M")
    return {"title": Path(folder).name, "made": made, "items": items}


def plain(text):
    """让 * _ < 这些符号原样显示，不被当成 Markdown 的格式。"""
    text = re.sub(r"([\\`*_<\[\]$~|])", r"\\\1", text)
    return re.sub(r"^([#>+=-]|\d+(?=[.)]))", lambda m: m[1] + "\\" if m[1].isdigit() else "\\" + m[1], text)


def picture_text(time, image, picture):
    """缩小的图点一下可以打开原图。用的都是最普通的写法，各种笔记软件才都能显示。"""
    if picture == "hide":
        return f"[查看 {time} 的画面]({image})"
    if not PICTURES[picture]:
        return f"![{time} 的画面]({image})"
    return f"[![{time} 的画面]({image.replace('images/', f'images/{picture}/')})]({image})"


def shrink(folder, images, picture):
    """按需要生成中图或小图，原图不变。"""
    if not PICTURES[picture]:
        return
    from PIL import Image  # 只有这里用到，打开窗口时不用加载
    place = Path(folder) / "images" / picture
    place.mkdir(exist_ok=True)
    for image in images:
        source, target = Path(folder) / image, place / Path(image).name
        if source.exists() and not target.exists():
            with Image.open(source) as full:
                full.thumbnail((PICTURES[picture],) * 2, Image.LANCZOS)
                full.save(target.with_suffix(".tmp"), "JPEG", quality=88)
            os.replace(target.with_suffix(".tmp"), target)


def drop_shrunk(folder, keep=None):
    """删掉不再用的中图或小图。"""
    for kind, size in PICTURES.items():
        if size and kind != keep:
            shutil.rmtree(Path(folder) / "images" / kind, ignore_errors=True)


def change_pictures(picture, report):
    """把结果文件夹里的 Markdown 都改成同样的图片设置。report(第几份, 共几份)；返回 (共几份, 没改成的文件)。"""
    notes, failed = [], []
    for folder, inner, files in os.walk(RESULTS):
        if "images" in inner:
            inner.remove("images")
            notes += [Path(folder) / name for name in files if name.endswith(".md")]
    for n, note in enumerate(notes, 1):
        report(n, len(notes))
        new_file = note.with_name(note.name + ".tmp")
        try:
            text = note.read_bytes().decode("utf-8")
            images = {image for _, image in PICTURE.findall(text)}
            if not images:
                continue
            shrink(note.parent, images, picture)
            new = PICTURE.sub(lambda m: picture_text(m[1], m[2], picture), text)
            if new != text:
                new_file.write_bytes(new.encode("utf-8"))
                os.replace(new_file, note)
            drop_shrunk(note.parent, picture)
        except (OSError, ValueError):
            new_file.unlink(missing_ok=True)
            failed.append(note)
    return len(notes), failed


def markdown(data, picture="big"):
    """画面没变化的几句话放在一起，后面跟一张图和图里的代码。"""
    items = data["items"]
    parts = [f"# {plain(data['title'])}", f"共 {len(items)} 句，{data['made']} 提取"]
    for image, group in itertools.groupby(items, key=lambda item: item["image"]):
        group = list(group)
        first, last = group[0], group[-1]
        parts.append(f"## {first['time']}" + (f" – {last['time']}" if len(group) > 1 else ""))
        for item in group:
            parts.append(plain(item["text"]) if len(group) == 1 else f"**{item['time']}** {plain(item['text'])}")
        parts.append(picture_text(first["time"], image, picture))
        shown = first.get("code") or first["screen"]
        if shown:
            fence = "`" * max([3] + [len(run) + 1 for run in re.findall("`+", shown)])
            parts.append(f"{fence}\n{shown}\n{fence}")
    return "\n\n".join(parts) + "\n"


def refresh_pages():
    """只换页面的样子，里面的文字和图片不变。"""
    begin, _, end = template().partition(PLACE)
    for folder, inner, files in os.walk(RESULTS):
        if "index.html" not in files:
            continue
        inner[:] = [d for d in inner if d != "images"]
        page = Path(folder) / "index.html"
        try:
            text = page.read_text("utf-8")
            if text.startswith(begin) and text.endswith(end):
                continue
            data = DATA.search(text)
            if data and "items" in json.loads(data[1]):
                new = page.with_name("index.tmp")
                new.write_text(begin + data[1] + end, "utf-8", newline="\n")
                os.replace(new, page)
        except (OSError, ValueError):
            continue  # 正在打开或改过的页面，保持原样
