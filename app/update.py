"""在线更新：到 GitHub 查有没有新版本，下载后替换软件自己的文件。"""
import io
import json
import re
import ssl
import subprocess
import sys
import urllib.request
import winreg
import zipfile
from pathlib import Path

APP = Path(__file__).resolve().parent
ROOT = APP.parent
REPO = "4563599/video"
VERSION_URLS = [
    f"https://raw.githubusercontent.com/{REPO}/main/app/version.json",
    f"https://api.github.com/repos/{REPO}/contents/app/version.json",
]
ZIP_URL = f"https://github.com/{REPO}/archive/refs/heads/main.zip"
EXE = "视频提取.exe"
REQUIRED = {"app/main.py", "app/extract.py", "app/ocr.py", "app/layout.py", "app/pages.py", "app/folders.py",
            "app/update.py", "app/components.py", "app/check.py", "app/viewer.html", "app/icon.ico",
            "app/requirements.txt", "app/version.json", EXE}
REGISTRY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\VideoExtract"  # 安装程序写的


class UpdateError(Exception):
    """可以直接显示给用户看的错误。"""


def parse(text):
    """检查版本信息的格式，返回 {version, notes}。"""
    try:
        info = json.loads(text)
        version, notes = info["version"], info["notes"]
        if not re.fullmatch(r"\d+\.\d+\.\d+", version) or not all(isinstance(n, str) for n in notes):
            raise ValueError
    except (ValueError, KeyError, TypeError):
        raise UpdateError("读到的版本信息不正确，请稍后再试") from None
    return {"version": version, "notes": notes}


def current():
    return parse((APP / "version.json").read_text("utf-8"))


def number(info):
    return tuple(map(int, info["version"].split(".")))


def is_newer(info):
    return number(info) > number(current())


def open_url(url, headers, timeout):
    context = ssl.create_default_context()
    try:  # 新装的 Windows 可能还缺根证书，用 pip 自带的补上
        from pip._vendor import certifi
        context.load_verify_locations(certifi.where())
    except (ImportError, OSError):
        pass
    request = urllib.request.Request(url, headers={"User-Agent": "video-extract", **headers})
    return urllib.request.urlopen(request, timeout=timeout, context=context)


def fetch(url, limit):
    with open_url(url, {"Accept": "application/vnd.github.raw, */*", "Cache-Control": "no-cache"}, 20) as response:
        data = response.read(limit + 1)
    if len(data) > limit:
        raise UpdateError("下载到的文件大小不对，已取消更新")
    return data


def latest():
    """返回 GitHub 上最新版本的信息。"""
    for url in VERSION_URLS:
        try:
            return parse(fetch(url, 100_000))
        except (OSError, UpdateError):
            continue
    raise UpdateError("连不上 GitHub，请检查网络后再试")


def wanted(name):
    """只更新软件自己的文件，组件、模型和用户的数据绝不能碰。说明和 .bat 只有原来就有时才更新。"""
    return name.startswith("app/") or name == EXE or "/" not in name and (ROOT / name).exists()


def unpack(data):
    """检查下载的压缩包，返回 {相对路径: 内容}。有任何不对就不更新。"""
    files = {}
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as package:
            for item in package.infolist():
                name = item.filename.partition("/")[2]
                if item.is_dir() or not name:
                    continue
                parts = name.split("/")
                if "" in parts or ".." in parts or "\\" in name or ":" in name:
                    raise ValueError(name)
                if wanted(name):
                    files[name] = package.read(item)
        if not REQUIRED <= files.keys():
            raise ValueError("缺少文件")
        for name, content in files.items():
            if name.endswith(".py"):
                compile(content, name, "exec")
    except (zipfile.BadZipFile, ValueError, SyntaxError, EOFError):
        raise UpdateError("下载的更新不完整，没有改动任何文件，请再试一次") from None
    if not is_newer(parse(files["app/version.json"])):
        raise UpdateError("新版本还在同步，请过几分钟再试")
    return files


def replace(files):
    """替换文件；中途失败就全部恢复。版本号最后写，没写完下次还会提示更新。"""
    before = {}
    try:
        for name in sorted(files, key=lambda n: n == "app/version.json"):
            path = ROOT / name
            old = path.read_bytes() if path.exists() else None
            if old == files[name]:
                continue
            before[path] = old
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(files[name])
    except OSError as e:
        for path, old in before.items():
            try:
                path.unlink(missing_ok=True) if old is None else path.write_bytes(old)
            except OSError:
                pass
        raise UpdateError(f"替换文件时出错，已恢复成原来的版本（{e.strerror}）") from None


def pull():
    """用 git clone 安装的，用 Git 更新。自己改过的文件不会被覆盖。"""
    try:
        result = subprocess.run(["git", "-C", str(ROOT), "pull", "--ff-only", "origin", "main"],
                                capture_output=True, timeout=120, stdin=subprocess.DEVNULL,
                                creationflags=subprocess.CREATE_NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired):
        raise UpdateError("没有更新成功，请在这个文件夹里手动运行 git pull") from None
    if result.returncode:
        raise UpdateError("没有更新成功：这份代码有改动或网络不通，请在这个文件夹里手动运行 git pull")


def install():
    """下载并替换成最新版本。组件和模型有变化时，新版本打开后会自己补齐，见 components.py。"""
    if (ROOT / ".git").exists():
        pull()
    else:
        try:
            data = fetch(ZIP_URL, 50_000_000)
        except OSError:
            raise UpdateError("下载更新失败，请检查网络后再试") from None
        replace(unpack(data))


def restart(videos):
    subprocess.Popen([sys.executable, str(APP / "main.py"), "--updated", *videos], cwd=ROOT)


def register():
    """在线更新后，让 Windows 的「应用」列表也显示新版本号。"""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, REGISTRY, 0, winreg.KEY_READ | winreg.KEY_SET_VALUE) as key:
            if Path(winreg.QueryValueEx(key, "InstallLocation")[0]) == ROOT:
                winreg.SetValueEx(key, "DisplayVersion", 0, winreg.REG_SZ, current()["version"])
    except OSError:
        pass  # 不是用安装程序装的
