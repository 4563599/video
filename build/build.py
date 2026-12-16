"""打包安装程序：把软件、Python 和全部组件装进一个 exe，放到「安装包」文件夹。

代码都从 git 里取，还没提交的改动也会带上。改了 launcher.cs 或图标以后，加 --launcher 重新生成 视频提取.exe。
识别模型不放进去，软件第一次打开时自己下载。
"""
import argparse
import io
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))
import update

WORK = ROOT / "tools" / "打包"
OUTPUT = ROOT / "安装包" / "VideoExtract-Setup.exe"  # GitHub 的下载文件名不能有中文
UV = ROOT / "tools" / "uv.exe"
CSC = Path(os.environ["SystemRoot"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
PYTHON = "3.11.18"
# 用不到的部分：开发文件、自带的编辑器、OpenCV 读视频的库（软件用 PyAV 读）
UNUSED = ("include/", "libs/", "Scripts/", "Lib/idlelib/", "Lib/turtledemo/", "Lib/lib2to3/", "Lib/ensurepip/",
          "Lib/EXTERNALLY-MANAGED", "Lib/site-packages/setuptools", "Lib/site-packages/_distutils_hack/",
          "Lib/site-packages/distutils-precedence.pth", "Lib/site-packages/cv2/opencv_videoio_ffmpeg")
SOURCES = {".h", ".hpp", ".c", ".cpp", ".pxd", ".pyx", ".pyi", ".lib", ".pdb"}  # 编译时才用
# onnxruntime 需要，有的电脑上没有
MICROSOFT = ("msvcp140.dll", "msvcp140_1.dll")


def run(*command, **options):
    result = subprocess.run([str(c) for c in command], cwd=ROOT, **options)
    if result.returncode:
        sys.exit(f"这一步没有成功：{Path(command[0]).name} {command[1]}")
    return result.stdout


def snapshot():
    """现在的代码（包括没提交的）在 git 里的编号，不影响正常的暂存区。"""
    env = {**os.environ, "GIT_INDEX_FILE": str(WORK / "index")}
    run("git", "read-tree", "HEAD", env=env)
    run("git", "add", "-A", env=env)
    return run("git", "write-tree", env=env, stdout=subprocess.PIPE, text=True).strip()


def compile_exe(tree, source, output, *extra):
    for name in (source, "app.manifest"):
        (WORK / name).write_bytes(run("git", "show", f"{tree}:build/{name}", stdout=subprocess.PIPE))
    version = update.current()["version"]
    (WORK / "version.cs").write_text(
        f'[assembly: System.Reflection.AssemblyFileVersion("{version}.0")]\n'
        f'[assembly: System.Reflection.AssemblyInformationalVersion("{version}")]\n', "utf-8")
    run(CSC, "/nologo", "/codepage:65001", "/optimize+", "/target:winexe", f"/win32icon:{ROOT / 'app/icon.ico'}",
        f"/win32manifest:{WORK / 'app.manifest'}", "/r:System.IO.Compression.dll", "/r:System.IO.Compression.FileSystem.dll",
        f"/out:{output}", *extra, WORK / source, WORK / "version.cs")


def make_runtime():
    """一份完整的 Python 和组件，复制到哪台电脑都能用。"""
    env = {**os.environ, "UV_PYTHON_INSTALL_DIR": str(WORK / "python"), "UV_PYTHON_INSTALL_REGISTRY": "0",
           "UV_PYTHON_INSTALL_BIN": "0", "UV_CACHE_DIR": str(WORK / "cache"), "UV_PYTHON_CACHE_DIR": str(WORK / "cache/python")}
    shutil.rmtree(WORK / "python", ignore_errors=True)
    run(UV, "python", "install", PYTHON, env=env)
    folder = WORK / "python" / f"cpython-{PYTHON}-windows-x86_64-none"
    run(UV, "pip", "install", "--python", folder / "python.exe", "--system", "--break-system-packages", "--no-deps",
        "--only-binary", ":all:", "--link-mode", "copy", "-r", "app/requirements.txt", env=env)
    return folder


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--launcher", action="store_true", help="重新生成 视频提取.exe")
    args = parser.parse_args()
    WORK.mkdir(parents=True, exist_ok=True)
    OUTPUT.parent.mkdir(exist_ok=True)

    tree = snapshot()
    if args.launcher:
        compile_exe(tree, "launcher.cs", ROOT / update.EXE)
        tree = snapshot()

    print("\n[1/3] 准备 Python 和组件")
    runtime = make_runtime()

    print("\n[2/3] 压缩")
    compile_exe(tree, "setup.cs", WORK / "uninstall.exe")
    payload = WORK / "payload.zip"
    with zipfile.ZipFile(payload, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as package:
        def add(name, content):
            if content.startswith(b"%TSD-Header-" + b"###%"):
                sys.exit(f"{name} 被加密软件加密了，别的电脑打不开，没有打包。")
            package.writestr(name, content)

        code = run("git", "archive", "--format=zip", tree, "app", update.EXE, stdout=subprocess.PIPE)
        with zipfile.ZipFile(io.BytesIO(code)) as files:
            names = {n for n in files.namelist() if not n.endswith("/")}
            if not update.REQUIRED <= names:
                sys.exit(f"缺少文件：{update.REQUIRED - names}")
            for name in sorted(names):
                add(name, files.read(name))
        add("卸载.exe", (WORK / "uninstall.exe").read_bytes())
        for path in sorted(runtime.rglob("*")):
            name = path.relative_to(runtime).as_posix()
            if (path.is_file() and path.suffix not in SOURCES and not name.startswith(UNUSED)
                    and "__pycache__" not in path.parts):
                add(f"runtime/{name}", path.read_bytes())
        for name in MICROSOFT:
            add(f"runtime/{name}", (Path(os.environ["SystemRoot"]) / "System32" / name).read_bytes())

    print("\n[3/3] 生成安装程序")
    compile_exe(tree, "setup.cs", OUTPUT, f"/resource:{payload},payload.zip")
    payload.unlink()
    shutil.rmtree(WORK / "python")
    print(f"\n打包完成：{OUTPUT}（{OUTPUT.stat().st_size / 1e6:.0f} MB，版本 {update.current()['version']}）")


if __name__ == "__main__":
    main()
