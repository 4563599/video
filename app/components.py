"""检查软件需要的组件和模型：缺哪个、哪个变了，就只下载哪个，中断后接着下。"""
import errno
import hashlib
import importlib.metadata
import importlib.util
import json
import re
import shutil
import subprocess
import sys
import time
from http.client import HTTPException

from update import APP, ROOT, UpdateError, open_url

MODELS = ROOT / "models"
RECORD = MODELS / "已下载.json"           # 模型文件 -> 校验值
CHECKED = ROOT / "runtime" / "checked.txt"  # 检查通过的那一套组件和模型
REQUIREMENTS = APP / "requirements.txt"
INDEXES = ("https://pypi.org/simple/", "https://pypi.tuna.tsinghua.edu.cn/simple/")

SENSE = "csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17/resolve/main"
QWEN = "csukuangfj2/sherpa-onnx-qwen3-asr-0.6B-int8-2026-03-25/resolve/main"
QWEN_FIRST = "https://www.modelscope.cn/models/zengshuishui/Qwen3-ASR-onnx/resolve/master"
OCR = "https://www.modelscope.cn/models/RapidAI/RapidOCR/resolve"


def hub(path):
    return [f"https://huggingface.co/{path}", f"https://hf-mirror.com/{path}"]


# 保存位置、大小、SHA-256、下载地址（前面的不行就换后面的）。换模型只要改这里
FILES = [
    ("sense_voice.int8.onnx", 239233841, "c71f0ce00bec95b07744e116345e33d8cbbe08cef896382cf907bf4b51a2cd51",
     hub(f"{SENSE}/model.int8.onnx")),
    ("tokens.txt", 315894, "f449eb28dc567533d7fa59be34e2abca8784f771850c78a47fb731a31429a1dc",
     hub(f"{SENSE}/tokens.txt")),
    ("silero_vad.onnx", 643854, "9e2449e1087496d8d4caba907f23e0bd3f78d91fa552479bb9c23ac09cbb1fd6",
     ["https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/silero_vad.onnx"]),
    ("qwen3_asr/conv_frontend.onnx", 44148281, "d22dc4423e0940e49884e903d2ea2f7e5567c14fc1aed97e4e26d6b8f208ef9e",
     [f"{QWEN_FIRST}/model_0.6B/conv_frontend.onnx", *hub(f"{QWEN}/conv_frontend.onnx")]),
    ("qwen3_asr/encoder.int8.onnx", 182491662, "60748d3e6744a57c9c91e1b17424a6c2990567e8adceb0783940c03ed98fa9d9",
     [f"{QWEN_FIRST}/model_0.6B/encoder.int8.onnx", *hub(f"{QWEN}/encoder.int8.onnx")]),
    ("qwen3_asr/decoder.int8.onnx", 755914231, "4f6885be5959ae26af3089d38ee7972c5fafbeeb1cf8d5e76eab6d8b61ca5771",
     [f"{QWEN_FIRST}/model_0.6B/decoder.int8.onnx", *hub(f"{QWEN}/decoder.int8.onnx")]),
    ("qwen3_asr/tokenizer/merges.txt", 1671853, "8831e4f1a044471340f7c0a83d7bd71306a5b867e95fd870f74d0c5308a904d5",
     [f"{QWEN_FIRST}/tokenizer/merges.txt", *hub(f"{QWEN}/tokenizer/merges.txt")]),
    ("qwen3_asr/tokenizer/tokenizer_config.json", 12487, "4942d005604266809309cabc9f4e9cb89ce855d59b14681fdc0e1cc62ea26c4c",
     [f"{QWEN_FIRST}/tokenizer/tokenizer_config.json", *hub(f"{QWEN}/tokenizer/tokenizer_config.json")]),
    ("qwen3_asr/tokenizer/vocab.json", 2776833, "ca10d7e9fb3ed18575dd1e277a2579c16d108e32f27439684afa0e10b1440910",
     [f"{QWEN_FIRST}/tokenizer/vocab.json", *hub(f"{QWEN}/tokenizer/vocab.json")]),
    ("ocr_det.onnx", 62119454, "92078b7355007ccfffcd4c8cd441a3afd4538904d06881b29a155e1e679907c2",
     [f"{OCR}/{v}/onnx/PP-OCRv6/det/PP-OCRv6_det_medium.onnx" for v in ("v3.10.1", "master")]),
    ("ocr_rec.onnx", 76629984, "eef444829dbbe18d7fea59a3f6eb75647518d2b3a9568d27c92e42940204894b",
     [f"{OCR}/{v}/onnx/PP-OCRv6/rec/PP-OCRv6_rec_medium.onnx" for v in ("v3.10.1", "master")]),
]


class Paused(Exception):
    """用户点了暂停。"""


class Broken(Exception):
    """下载到的内容不对。"""


def digest(path):
    with open(path, "rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def python(*args):
    return [sys.executable.replace("pythonw.exe", "python.exe"), *args]


def signature():
    """这个版本需要的组件和模型的标记，有任何变化就会不同。"""
    text = "\n".join(REQUIREMENTS.read_text("utf-8").split()) + "".join(f[0] + f[2] for f in FILES)
    return hashlib.sha256(text.encode()).hexdigest()


# ------------------------------------------------------------ 组件

def plain(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def wrong_packages():
    """和清单不一样的组件：(多余的, 缺少或版本不对的)。"""
    want = {plain(n): v for n, v in re.findall(r"^([\w.-]+)==(\S+)", REQUIREMENTS.read_text("utf-8"), re.M)}
    have = {plain(d.name): d.version for d in importlib.metadata.distributions() if d.name}
    lack = [f"{n}=={v}" for n, v in want.items() if have.get(n) != v]
    return [n for n in have if n not in want and n not in ("pip", "setuptools", "wheel")], lack


def run(command, log, report=None):
    """运行一条命令，返回是否成功。report 会收到正在下载的文件名。"""
    with subprocess.Popen(command, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                          encoding="utf-8", errors="replace", creationflags=subprocess.CREATE_NO_WINDOW) as process:
        for line in process.stdout:
            print(line, end="", file=log)
            if report and (found := re.search(r"Downloading (\w+)\S*\.whl\S*( \(.+\))?", line)):
                report(f"正在更新组件：{found[1]}{found[2] or ''}", state="packages")
    return process.returncode == 0


def fix_packages(report, log):
    """只换有变化的组件。先卸掉多余的，避免新旧两个组件抢同一个位置。"""
    extra, lack = wrong_packages()
    if not lack:
        return
    report("正在更新组件…", state="packages")
    if not importlib.util.find_spec("pip"):
        run(python("-m", "ensurepip"), log)
    pip = python("-X", "utf8", "-m", "pip", "--disable-pip-version-check", "--no-input")
    if extra:
        run([*pip, "uninstall", "-y", *extra], log)
    for index in INDEXES:
        if run([*pip, "install", "--no-deps", "--only-binary", ":all:", "--progress-bar", "off",
                "--index-url", index, *lack], log, report):
            return
    raise UpdateError("组件没有更新成功，请检查网络后再试")


# ------------------------------------------------------------ 模型

def read_record():
    try:
        record = json.loads(RECORD.read_text("utf-8"))
        return record if isinstance(record, dict) else {}
    except (OSError, ValueError):
        return {}


def write_record(name, sha256):
    RECORD.write_text(json.dumps({**read_record(), name: sha256}, ensure_ascii=False, indent=1), "utf-8")


def missing_models(report):
    """返回要下载的模型。以前装好、没有记录的，算一次校验值来确认。"""
    record, lack = read_record(), []
    for file in FILES:
        name, size, sha256, _ = file
        path = MODELS / name
        if not path.exists() or path.stat().st_size != size:
            lack.append(file)
        elif record.get(name) != sha256:
            report("正在检查识别模型…")
            if digest(path) == sha256:
                write_record(name, sha256)
            else:
                lack.append(file)
    return lack


def fetch(url, part, size, advance, paused):
    """接着上次的位置下载；advance 会收到这个文件已经下载的大小。"""
    start = part.stat().st_size if part.exists() else 0
    if start >= size:
        return
    with open_url(url, {"Range": f"bytes={start}-"} if start else {}, 30) as response:
        if start and response.status != 206:
            start = 0  # 这个地址不支持接着下，只能重新开始
        with open(part, "ab" if start else "wb") as file:
            while not paused() and (data := response.read(1 << 18)):
                start += len(data)
                if start > size:
                    raise Broken
                file.write(data)
                advance(start)


def download(file, advance, paused):
    name, size, sha256, urls = file
    path = MODELS / name
    part = path.with_name(path.name + ".part")
    path.parent.mkdir(parents=True, exist_ok=True)
    for url in urls * 3:
        if paused():
            raise Paused
        try:
            fetch(url, part, size, advance, paused)
        except (OSError, HTTPException) as e:
            if isinstance(e, OSError) and e.errno == errno.ENOSPC:
                raise UpdateError("硬盘空间不够，请清理后再继续") from None
            continue  # 中途断了，换个地址接着下
        except Broken:
            part.unlink()
            continue
        if paused():
            raise Paused
        if part.stat().st_size < size:
            continue
        if digest(part) == sha256:
            part.replace(path)
            write_record(name, sha256)
            return
        part.unlink()  # 内容不对，重新下载
    raise UpdateError("识别模型没有下载完，请检查网络后点「继续」，会接着下")


def amount(size):
    return f"{size / 1e9:.2f} GB" if size >= 1e9 else f"{size / 1e6:.0f} MB"


def fix_models(report, paused):
    lack = missing_models(report)
    if not lack:
        return
    sizes = {}
    for name, size, *_ in lack:
        part = MODELS / (name + ".part")
        sizes[name] = min(part.stat().st_size, size) if part.exists() else 0
    total, begin = sum(f[1] for f in lack), sum(sizes.values())
    MODELS.mkdir(exist_ok=True)
    if shutil.disk_usage(MODELS).free < total - begin + 200_000_000:
        raise UpdateError(f"硬盘空间不够，还需要 {amount(total - begin + 200_000_000)}，请清理后再继续")
    recent = [(time.monotonic(), begin)]  # 最近几秒的进度，用来算速度

    def show(name, size):
        sizes[name] = size
        now, done = time.monotonic(), sum(sizes.values())
        if now - recent[-1][0] < 0.3 and done < total:
            return
        recent.append((now, done))
        while now - recent[0][0] > 8 and len(recent) > 2:
            recent.pop(0)
        speed = max(0, done - recent[0][1]) / max(now - recent[0][0], 0.1)
        text = f"正在下载识别模型：{amount(done)} / {amount(total)}"
        if speed > 1000 and now - recent[0][0] > 2:
            left = (total - done) / speed
            text += f"，每秒 {speed / 1e6:.1f} MB，还要" + (f" {left / 60:.0f} 分钟" if left > 90 else "不到 2 分钟")
        report(text, done / total, "models")

    report(f"正在下载识别模型：{amount(begin)} / {amount(total)}", begin / total, "models")
    for file in lack:
        download(file, lambda size, name=file[0]: show(name, size), paused)


# ------------------------------------------------------------ 入口

def prepare(report, paused):
    """补齐组件和模型。report(说明, 进度, state)，state：packages 不能打断，models 可以暂停。
    paused() 为真时停下来，下次接着下。"""
    mark = signature()
    sizes_ok = all((MODELS / f[0]).exists() and (MODELS / f[0]).stat().st_size == f[1] for f in FILES)
    if sizes_ok and CHECKED.exists() and CHECKED.read_text("utf-8") == mark:
        return
    with open(ROOT / "错误日志.txt", "a", encoding="utf-8") as log:
        fix_packages(report, log)
        fix_models(report, paused)
        report("正在检查能不能正常运行…")
        log.flush()
        if not run(python("-X", "utf8", str(APP / "check.py")), log):
            raise UpdateError("组件和模型都有了，但运行不起来，原因见「错误日志.txt」")
    CHECKED.write_text(mark, "utf-8")
