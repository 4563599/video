"""在文件夹里找视频，并定好每个视频的结果放在哪里。"""
import ctypes
import functools
import os
import re
from collections import Counter
from pathlib import Path

from pages import RESULTS

FORMATS = (".mp4", ".flv", ".mkv", ".avi", ".mov", ".wmv", ".webm", ".m4v", ".ts", ".mpg", ".mpeg", ".3gp", ".rmvb")

# 和资源管理器的顺序一样：第 2 课排在第 10 课前面
in_order = functools.cmp_to_key(ctypes.windll.shlwapi.StrCmpLogicalW)


def is_video(path):
    kind = path.suffix.lower()
    if kind not in FORMATS or path.name.startswith("._"):
        return False
    if kind != ".ts":
        return True
    # TypeScript 代码的扩展名也是 .ts，要看内容才能分清
    try:
        with open(path, "rb") as f:
            head = f.read(189)
    except OSError:
        return False
    return len(head) == 189 and head[0] == head[188] == 0x47


def find_videos(top):
    """返回 [(视频, 所在文件夹, 结果文件夹)]。结果文件夹的名字和层级与原来一样，所以再选一次就知道哪些做过了。"""
    top = Path(top)
    name = top.name or re.sub(r"\W+", " ", top.drive).strip()
    found = []
    for folder, inner, files in os.walk(top):
        inner[:] = sorted((d for d in inner if not d.startswith("$")), key=in_order)
        here = Path(folder)
        inside = here.relative_to(top)
        videos = [here / f for f in sorted(files, key=in_order) if is_video(here / f)]
        same = Counter(v.stem.rstrip(" .").lower() for v in videos)
        for video in videos:
            own = video.stem.rstrip(" .")
            if same[own.lower()] > 1:  # 只有扩展名不同的视频，用完整的文件名区分
                own = video.name
            found.append((video, str(inside) if inside.parts else name, RESULTS / name / inside / own))
    return found
