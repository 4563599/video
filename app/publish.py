"""发布新版本：检查代码、写版本号、提交并上传到 GitHub。只在开发的电脑上用。

双击「发布新版本.bat」按提示操作，或者：
    runtime\\Scripts\\python.exe app\\publish.py --note "新增某某功能" --yes
"""
import argparse
import json
import subprocess
import sys

import update

ROOT = update.ROOT
VERSION = update.APP / "version.json"


def git(*args, check=True, show=False):
    result = subprocess.run(["git", "-c", "core.quotepath=false", *args], cwd=ROOT, encoding="utf-8",
                            errors="replace", stdout=None if show else subprocess.PIPE,
                            stderr=None if show else subprocess.PIPE)
    if check and result.returncode:
        sys.exit(f"Git 出错：git {' '.join(args)}\n{result.stderr or ''}")
    return result if show or not check else result.stdout.rstrip()


def published():
    """GitHub 上的版本信息；第一个版本没有版本文件，算 1.0.0。"""
    result = git("show", "origin/main:app/version.json", check=False)
    return update.parse(result.stdout) if result.returncode == 0 else {"version": "1.0.0", "notes": []}


def push():
    print("\n正在上传…")
    if git("push", "origin", "main", check=False, show=True).returncode:
        sys.exit("没有传上去。改动已经保存在本机，网络正常后再运行一次就会接着上传。")
    print(f"\n发布成功：{update.current()['version']}。其他电脑打开软件时会提示更新（最多晚几分钟）。")


def ask_notes():
    print("\n这次更新了什么？一行写一条，写完直接按回车结束：")
    notes = []
    while line := input(f"  {len(notes) + 1}. ").strip():
        notes.append(line)
    return notes


def check_code():
    print("\n检查代码…")
    for path in update.APP.glob("*.py"):
        try:
            compile(path.read_bytes(), path.name, "exec")
        except SyntaxError as e:
            sys.exit(f"{path.name} 第 {e.lineno} 行有语法错误，没有发布。")
    code = "import sys; sys.path.insert(0, 'app'); import main, extract, tkinter; main.Window(tkinter.Tk())"
    for command in (["-c", code], ["app/check.py"]):
        if subprocess.run([sys.executable, "-B", *command], cwd=ROOT).returncode:
            sys.exit("软件运行不起来，没有发布。请先修好上面的错误。")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--note", action="append", help="更新内容，可以写多次")
    parser.add_argument("--version", help="版本号，不写就自动加一")
    parser.add_argument("--yes", action="store_true", help="不再确认，直接发布")
    args = parser.parse_args()

    if git("branch", "--show-current") != "main":
        sys.exit("现在不在 main 分支，没有发布。")
    print("正在和 GitHub 对比…")
    git("fetch", "origin", "main")
    if git("merge-base", "--is-ancestor", "origin/main", "HEAD", check=False).returncode:
        sys.exit("GitHub 上有本机没有的改动，请先运行 git pull，再发布。")

    online = published()
    changes = git("status", "--short")
    commits = git("log", "--oneline", "origin/main..HEAD")
    if not changes and not commits:
        sys.exit(f"没有任何改动，不需要发布（当前版本 {online['version']}）。")
    if not changes and update.number(update.current()) > update.number(online):
        print(f"上次的 {update.current()['version']} 还没有传上去。")
        return push()
    print(f"\n要发布的改动：\n{commits}\n{changes}".rstrip())

    major, minor, patch = update.number(online)
    version = args.version or f"{major}.{minor}.{patch + 1}"
    notes = args.note or ask_notes()
    if not notes:
        sys.exit("没有写更新内容，已取消。")
    if not args.version and not args.yes:
        version = input(f"\n版本号（直接回车用 {version}）：").strip() or version
    try:
        info = update.parse(json.dumps({"version": version, "notes": notes}))
    except update.UpdateError:
        sys.exit("版本号要写成 1.2.3 这样的格式，没有发布。")
    if update.number(info) <= update.number(online):
        sys.exit(f"版本号要比 {online['version']} 大，没有发布。")

    check_code()
    if not args.yes and input(f"\n发布 {version}？其他电脑会收到更新提示。输入 y 确认：").strip().lower() != "y":
        sys.exit("已取消，没有发布。")
    VERSION.write_text(json.dumps(info, ensure_ascii=False, indent=2) + "\n", "utf-8", newline="\n")
    git("add", "-A")
    if git("grep", "--cached", "-l", "--fixed-strings", "%TSD-Header-" + "###%", check=False).stdout.strip():
        git("reset", "-q")
        sys.exit("有文件被加密软件加密了，传上去别的电脑打不开，没有发布。")
    git("commit", "-q", "-m", "；".join(notes))
    push()


if __name__ == "__main__":
    main()
