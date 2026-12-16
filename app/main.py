"""视频提取的主窗口：选视频、选文字来源、看进度、打开结果。"""
import ctypes
import json
import os
import queue
import subprocess
import sys
import tempfile
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import update
from pages import RESULTS, ROOT, refresh_pages

APP = Path(__file__).resolve().parent
FORMATS = "*.mp4 *.flv *.mkv *.avi *.mov *.wmv *.webm *.m4v *.ts *.mpg *.mpeg *.3gp *.rmvb"
LANGUAGES = {"自动判断": "auto", "中文": "zh", "英文": "en"}
AREAS = {"底部": "bottom", "顶部": "top", "整个画面": "full"}
CHECK_EVERY = 6 * 60 * 60 * 1000  # 软件一直开着时，每 6 小时检查一次新版本


class Window:
    def __init__(self, root):
        self.root = root
        self.jobs = {}            # 列表行 -> {path, state, page, message}
        self.events = queue.Queue()
        self.process = None
        self.stop_file = None
        self.running = False      # 用户要求继续处理
        self.active = False       # 有一个视频正在处理（停止后还要等它收尾）
        self.updating = False     # 正在下载和替换新版本
        self.offered = None       # 正在提示的新版本
        self.skipped = None       # 用户点了「以后再说」的版本
        self.build()
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.after(100, self.read_events)

    # ------------------------------------------------------------ 界面

    def build(self):
        root = self.root
        root.title(f"视频提取 {update.current()['version']}")
        scale = root.winfo_fpixels("1i") / 96
        px = lambda n: round(n * scale)
        root.geometry(f"{px(860)}x{px(560)}")
        root.minsize(px(720), px(440))
        style = ttk.Style()
        font = ("Microsoft YaHei UI", 10)
        style.configure(".", font=font)
        style.configure("Treeview", rowheight=px(30))
        style.configure("TButton", padding=(px(12), px(4)))
        root.columnconfigure(0, weight=1)
        root.rowconfigure(2, weight=1)
        pad = px(14)

        color = {"background": "#dcecf7"}
        self.banner = tk.Frame(root, **color)
        self.banner.grid(row=0, sticky="ew")
        self.banner.columnconfigure(0, weight=1)
        self.banner_text = tk.Label(self.banner, **color, foreground="#18212b", font=font,
                                    anchor="w", justify="left", wraplength=px(580))
        self.banner_text.grid(sticky="ew", padx=(pad, px(8)), pady=px(8))
        self.update_button = ttk.Button(self.banner, text="立即更新", command=self.start_update)
        self.update_button.grid(row=0, column=1)
        self.later_button = ttk.Button(self.banner, command=self.hide_banner)
        self.later_button.grid(row=0, column=2, padx=(px(8), pad))
        self.banner.grid_remove()

        top = ttk.Frame(root)
        top.grid(row=1, sticky="ew", padx=pad, pady=(pad, px(8)))
        ttk.Button(top, text="选择视频…", command=self.choose).pack(side="left")
        self.remove_button = ttk.Button(top, text="从列表移除", command=self.remove)
        self.remove_button.pack(side="left", padx=px(8))
        ttk.Button(top, text="打开结果文件夹", command=self.open_folder).pack(side="right")
        self.check_button = ttk.Button(top, text="检查更新", command=lambda: self.check_update(True))
        self.check_button.pack(side="right", padx=px(8))

        middle = ttk.Frame(root)
        middle.grid(row=2, sticky="nsew", padx=pad)
        middle.columnconfigure(0, weight=1)
        middle.rowconfigure(0, weight=1)
        self.table = ttk.Treeview(middle, columns=("name", "state"), show="headings")
        self.table.heading("name", text="视频", anchor="w")
        self.table.heading("state", text="状态", anchor="w")
        self.table.column("name", width=px(460))
        self.table.column("state", width=px(320))
        bar = ttk.Scrollbar(middle, command=self.table.yview)
        self.table.configure(yscrollcommand=bar.set)
        self.table.grid(sticky="nsew")
        bar.grid(row=0, column=1, sticky="ns")
        self.table.bind("<Double-1>", lambda e: self.open_result())
        self.table.bind("<<TreeviewSelect>>", lambda e: self.refresh())

        options = ttk.Frame(root)
        options.grid(row=3, sticky="ew", padx=pad, pady=px(12))
        self.mode = tk.StringVar(value="speech")
        ttk.Label(options, text="文字来源").grid(row=0, column=0, sticky="w", padx=(0, px(12)))
        ttk.Radiobutton(options, text="讲话内容", variable=self.mode, value="speech",
                        command=self.refresh).grid(row=0, column=1, sticky="w")
        ttk.Radiobutton(options, text="画面字幕", variable=self.mode, value="subtitle",
                        command=self.refresh).grid(row=1, column=1, sticky="w", pady=(px(6), 0))
        speech = ttk.Frame(options)
        speech.grid(row=0, column=2, sticky="w", padx=px(20))
        ttk.Label(speech, text="语言").pack(side="left")
        self.language = ttk.Combobox(speech, values=list(LANGUAGES), state="readonly", width=9)
        self.language.set("自动判断")
        self.language.pack(side="left", padx=px(8))
        self.ocr = tk.BooleanVar(value=True)
        self.ocr_box = ttk.Checkbutton(speech, text="同时识别画面里的代码和文字（会慢一些）", variable=self.ocr)
        self.ocr_box.pack(side="left", padx=px(8))
        subtitle = ttk.Frame(options)
        subtitle.grid(row=1, column=2, sticky="w", padx=px(20), pady=(px(6), 0))
        ttk.Label(subtitle, text="字幕位置").pack(side="left")
        self.area = ttk.Combobox(subtitle, values=list(AREAS), state="readonly", width=9)
        self.area.set("底部")
        self.area.pack(side="left", padx=px(8))

        bottom = ttk.Frame(root)
        bottom.grid(row=4, sticky="ew", padx=pad, pady=(0, pad))
        bottom.columnconfigure(0, weight=1)
        self.note = ttk.Label(bottom, anchor="w", justify="left", wraplength=px(480))
        self.note.grid(row=0, column=0, sticky="ew", padx=(0, px(12)))
        self.meter = ttk.Progressbar(bottom, maximum=1)
        self.meter.grid(row=1, column=0, sticky="ew", padx=(0, px(12)), pady=(px(6), 0))
        self.start_button = ttk.Button(bottom, text="开始提取", command=self.start_or_stop)
        self.start_button.grid(row=0, column=1, rowspan=2)
        self.open_button = ttk.Button(bottom, text="打开结果", command=self.open_result)
        self.open_button.grid(row=0, column=2, rowspan=2, padx=(px(8), 0))
        self.refresh()

    def refresh(self):
        speech = self.mode.get() == "speech"
        self.language.configure(state="readonly" if speech else "disabled")
        self.ocr_box.configure(state="normal" if speech else "disabled")
        self.area.configure(state="disabled" if speech else "readonly")
        waiting = any(j["state"] in ("waiting", "failed") for j in self.jobs.values())
        if self.updating:
            self.start_button.configure(state="disabled")
        elif self.active and not self.running:
            self.start_button.configure(text="正在停止…", state="disabled")
        else:
            self.start_button.configure(text="停止" if self.running else "开始提取",
                                        state="normal" if self.running or waiting else "disabled")
        picked = [self.jobs[r] for r in self.table.selection()]
        self.open_button.configure(
            state="normal" if len(picked) == 1 and picked[0]["state"] == "done" else "disabled")
        self.remove_button.configure(
            state="normal" if any(j["state"] != "running" for j in picked) else "disabled")
        current = next((j for j in self.jobs.values() if j["state"] == "running"), None)
        if current and not (len(picked) == 1 and picked[0]["state"] in ("done", "failed")):
            self.note.configure(text=f"{Path(current['path']).name}：{current['message']}")
        elif len(picked) == 1:
            self.note.configure(text=picked[0]["message"])
        elif not self.jobs:
            self.note.configure(text="点「选择视频」添加 MP4、FLV 等视频，可以一次选多个。")

    def update_job(self, row, state, message):
        self.jobs[row].update(state=state, message=message)
        self.table.set(row, "state", message)
        self.refresh()

    # ------------------------------------------------------------ 更新

    def show_banner(self, text, can_update):
        self.banner_text.configure(text=text)
        self.later_button.configure(text="以后再说" if can_update else "知道了")
        self.update_button.grid() if can_update else self.update_button.grid_remove()
        self.banner.grid()

    def hide_banner(self):
        self.skipped = self.offered
        self.banner.grid_remove()

    def auto_check(self):
        self.check_update(False)
        self.root.after(CHECK_EVERY, self.auto_check)

    def check_update(self, manual):
        """manual：用户自己点的，没有新版本或连不上时也要告诉他。"""
        if self.updating:
            return
        if manual:
            self.check_button.configure(state="disabled", text="正在检查…")

        def job():
            try:
                event = {"type": "latest", "info": update.latest()}
            except update.UpdateError as e:
                event = {"type": "check_failed", "message": str(e)}
            self.events.put((None, {**event, "manual": manual}))

        threading.Thread(target=job, daemon=True).start()

    def checked(self, event):
        if event["manual"]:
            self.check_button.configure(state="normal", text="检查更新")
        if self.updating:
            return
        if event["type"] == "check_failed":
            if event["manual"]:
                messagebox.showinfo("检查更新", event["message"], parent=self.root)
            return
        info = event["info"]
        if not update.is_newer(info):
            if event["manual"]:
                messagebox.showinfo("检查更新", f"已经是最新版本（{update.current()['version']}）", parent=self.root)
        elif event["manual"] or info["version"] != self.skipped:
            self.offered = info["version"]
            self.show_banner(f"发现新版本 {info['version']}：{'；'.join(info['notes'])}", True)

    def start_update(self):
        if self.active or self.running:
            messagebox.showinfo("更新", "正在处理视频。请等处理完，或者先点「停止」，再更新。", parent=self.root)
            return
        self.updating = True
        self.update_button.configure(state="disabled", text="正在更新…")
        self.later_button.configure(state="disabled")
        self.refresh()

        def job():
            try:
                event = {"type": "updated", "needs_install": update.install()}
            except update.UpdateError as e:
                event = {"type": "update_failed", "message": str(e)}
            except Exception as e:
                event = {"type": "update_failed", "message": f"更新时出错：{type(e).__name__}: {e}"}
            self.events.put((None, event))

        threading.Thread(target=job, daemon=True).start()

    def update_finished(self, event):
        if event["type"] == "updated":
            videos = [j["path"] for j in self.jobs.values() if j["state"] in ("waiting", "failed")]
            update.restart(event["needs_install"], videos)
            self.root.destroy()
            return
        self.updating = False
        self.update_button.configure(state="normal", text="重新更新")
        self.later_button.configure(state="normal")
        self.show_banner(event["message"], True)
        self.refresh()

    # ------------------------------------------------------------ 操作

    def choose(self):
        paths = filedialog.askopenfilenames(
            parent=self.root, title="选择视频", filetypes=[("视频文件", FORMATS), ("所有文件", "*.*")])
        self.add(paths)

    def add(self, paths):
        active = {j["path"] for j in self.jobs.values() if j["state"] in ("waiting", "running")}
        row = None
        for path in map(str, map(Path, paths)):
            if path in active:
                continue
            row = self.table.insert("", "end", values=(Path(path).name, "等待"))
            self.jobs[row] = {"path": path, "state": "waiting", "page": None, "message": "等待"}
        if row:
            self.table.selection_set(row)
            self.table.see(row)
        self.refresh()

    def remove(self):
        for row in self.table.selection():
            if self.jobs[row]["state"] != "running":
                self.table.delete(row)
                del self.jobs[row]
        self.refresh()

    def open_folder(self):
        RESULTS.mkdir(exist_ok=True)
        os.startfile(RESULTS)

    def open_result(self):
        picked = self.table.selection()
        if len(picked) != 1 or self.jobs[picked[0]]["state"] != "done":
            return
        page = self.jobs[picked[0]]["page"]
        if Path(page).exists():
            os.startfile(page)
        else:
            messagebox.showinfo("视频提取", "这份结果已经被移走或删除了。", parent=self.root)

    def start_or_stop(self):
        if self.running:
            self.running = False
            self.stop_current()
            self.refresh()
        else:
            # 失败的视频换个选项后可以直接重试
            for row, job in self.jobs.items():
                if job["state"] == "failed":
                    job["state"] = "waiting"
                    self.table.set(row, "state", "等待")
            self.running = True
            self.next_job()

    def stop_current(self):
        if self.stop_file:
            Path(self.stop_file).touch()

    def next_job(self):
        row = next((r for r, j in self.jobs.items() if j["state"] == "waiting"), None)
        if not self.running or row is None:
            self.running = False
            self.refresh()
            return
        self.stop_file = os.path.join(tempfile.gettempdir(), f"video-extract-{os.getpid()}-{row}.stop")
        Path(self.stop_file).unlink(missing_ok=True)
        command = [sys.executable.replace("pythonw.exe", "python.exe"), str(APP / "extract.py"),
                   self.jobs[row]["path"], "--mode", self.mode.get(),
                   "--language", LANGUAGES[self.language.get()], "--area", AREAS[self.area.get()],
                   "--stop-file", self.stop_file]
        if not self.ocr.get():
            command.append("--no-ocr")
        self.active = True
        self.meter["value"] = 0
        self.update_job(row, "running", "正在启动…")
        threading.Thread(target=self.work, args=(row, command), daemon=True).start()

    def work(self, row, command):
        """在后台线程里运行 extract.py，把进度放进队列。"""
        finished = False
        try:
            with open(ROOT / "错误日志.txt", "w", encoding="utf-8") as log:
                self.process = subprocess.Popen(
                    command, stdout=subprocess.PIPE, stderr=log, stdin=subprocess.DEVNULL,
                    encoding="utf-8", errors="replace", creationflags=subprocess.CREATE_NO_WINDOW)
                for line in self.process.stdout:
                    try:
                        event = json.loads(line)
                    except ValueError:
                        continue
                    finished = finished or event["type"] != "progress"
                    self.events.put((row, event))
                self.process.wait()
        except OSError as e:
            finished = True
            self.events.put((row, {"type": "error", "message": f"启动失败：{e}"}))
        if not finished:
            self.events.put((row, {"type": "error", "message": "处理时意外中断，原因见「错误日志.txt」"}))
        self.events.put((row, {"type": "end"}))

    def read_events(self):
        while not self.events.empty():
            row, event = self.events.get()
            kind = event["type"]
            if kind in ("latest", "check_failed"):
                self.checked(event)
            elif kind in ("updated", "update_failed"):
                self.update_finished(event)
                if kind == "updated":
                    return
            elif kind == "progress":
                self.meter["value"] = event["value"]
                self.update_job(row, "running", f"{event['label']}（{event['value']:.0%}）")
            elif kind == "done":
                self.meter["value"] = 1
                self.jobs[row]["page"] = event["page"]
                self.update_job(row, "done", f"完成，共 {event['count']} 句，双击打开")
            elif kind == "stopped":
                self.meter["value"] = 0
                self.update_job(row, "waiting", "已停止，点「开始提取」会重新处理")
            elif kind == "error":
                self.update_job(row, "failed", event["message"])
            elif kind == "end":
                self.process = None
                self.active = False
                Path(self.stop_file).unlink(missing_ok=True)
                self.stop_file = None
                self.next_job()
        self.root.after(100, self.read_events)

    def close(self):
        if self.updating:
            messagebox.showinfo("更新", "正在更新，请稍等一下。", parent=self.root)
            return
        if self.process:
            if not messagebox.askokcancel("视频提取", "正在处理视频，关闭后这个视频需要重新处理。确定关闭吗？",
                                          parent=self.root):
                return
            self.stop_current()
        self.root.destroy()


def main():
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except (AttributeError, OSError):
        pass
    root = tk.Tk()
    window = Window(root)
    window.add(p for p in sys.argv[1:] if Path(p).is_file())
    if "--updated" in sys.argv:
        info = update.current()
        window.show_banner(f"已更新到 {info['version']}：{'；'.join(info['notes'])}", False)
    root.after(1000, window.auto_check)
    threading.Thread(target=refresh_pages, daemon=True).start()
    root.mainloop()


if __name__ == "__main__":
    main()
