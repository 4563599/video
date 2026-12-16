"""生成结果网页；软件更新后，把以前的结果也换成新的页面。"""
import json
import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / "结果"
PLACE = "/*DATA*/null"


def template():
    return (Path(__file__).parent / "viewer.html").read_text("utf-8")


def save_page(folder, data):
    payload = json.dumps(data, ensure_ascii=False).replace("<", "\\u003c")
    (folder / "index.html").write_text(template().replace(PLACE, payload), "utf-8", newline="\n")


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
            data = re.search(r"^const data = (\{.*\});$", text, re.M)
            if data and "items" in json.loads(data[1]):
                new = page.with_name("index.tmp")
                new.write_text(begin + data[1] + end, "utf-8", newline="\n")
                os.replace(new, page)
        except (OSError, ValueError):
            continue  # 正在打开或改过的页面，保持原样
