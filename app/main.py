"""视频提取的主窗口：选视频或文件夹、选文字来源、看进度、打开结果。"""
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

import components
import update
from folders import FORMATS, find_videos
from pages import KINDS, RESULTS, ROOT, change_pictures, finished, load, refresh_pages, result_file, save

APP = Path(__file__).resolve().parent
LANGUAGES = {"自动判断": "auto", "中文": "zh", "英文": "en"}
FORMS = {"网页": ["html"], "Markdown": ["md"], "两种都要": ["html", "md"]}
SIZES = {"大图": "big", "中图": "middle", "小图": "small"}
SETTINGS = ROOT / "设置.json"
CHOICES = {"输出格式": list(FORMS), "图片": ["显示", "隐藏"], "图片大小": list(SIZES)}  # 第一个是默认的
AREAS = {"底部": "bottom", "顶部": "top", "整个画面": "full"}
CHECK_EVERY = 6 * 60 * 60 * 1000  # 软件一直开着时，每 6 小时检查一次新版本


def keep_awake(on):
    """处理视频时不让电脑自动睡眠，屏幕照常可以关。"""
    ctypes.windll.kernel32.SetThreadExecutionState(0x80000001 if on else 0x80000000)


def saved_choices():
    """上次选的输出格式和图片设置。"""
    try:
        saved = dict(json.loads(SETTINGS.read_text("utf-8")))
    except (OSError, ValueError, TypeError):
        saved = {}
    return {key: saved.get(key) if saved.get(key) in names else names[0] for key, names in CHOICES.items()}


class Window:
    def __init__(self, root):
        self.root = root
        self.jobs = {}            # 列表行 -> {path, state, message, result, summary, top, target}
        self.events = queue.Queue()
        self.process = None
        self.stop_file = None
        self.latest = ""          # 最近处理的那一行
        self.running = False      # 用户要求继续处理
        self.active = False       # 有一个视频正在处理（停止后还要等它收尾）
        self.updating = False     # 正在下载和替换新版本
        self.ready = False        # 组件和模型都齐了，可以提取
        self.setup = ""           # 正在准备："packages" 换组件，不能打断；"models" 下载模型，可以暂停；"check" 检查
        self.pause = threading.Event()
        self.changing = False     # 正在修改以前的 Markdown 笔记
        self.offered = None       # 正在提示的新版本
        self.skipped = None       # 用户点了「以后再说」的版本
        self.build()
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.after(100, self.read_events)

    # ------------------------------------------------------------ 界面

    def build(self):
        root = self.root
        root.title(f"视频提取 {update.current()['version']}")
        try:
            root.iconbitmap(default=str(APP / "icon.ico"))
        except tk.TclError:
            pass
        scale = root.winfo_fpixels("1i") / 96
        px = lambda n: round(n * scale)
        root.geometry(f"{px(860)}x{px(600)}")
        root.minsize(px(760), px(480))
        style = ttk.Style()
        font = ("Microsoft YaHei UI", 10)
        style.configure(".", font=font)
        style.configure("Treeview", rowheight=px(30))
        style.configure("TButton", padding=(px(12), px(4)))
        root.columnconfigure(0, weight=1)
        root.rowconfigure(3, weight=1)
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

        self.setup_panel = tk.Frame(root, **color)
        self.setup_panel.grid(row=1, sticky="ew")
        self.setup_panel.columnconfigure(0, weight=1)
        self.setup_text = tk.Label(self.setup_panel, **color, foreground="#18212b", font=font,
                                   anchor="w", justify="left", wraplength=px(640))
        self.setup_text.grid(sticky="ew", padx=(pad, px(8)), pady=(px(10), px(4)))
        self.setup_meter = ttk.Progressbar(self.setup_panel, maximum=1)
        self.setup_meter.grid(row=1, sticky="ew", padx=(pad, px(8)), pady=(0, px(12)))
        self.setup_button = ttk.Button(self.setup_panel, command=self.pause_or_prepare)
        self.setup_button.grid(row=0, column=1, rowspan=2, padx=(px(8), pad))
        self.setup_panel.grid_remove()

        top = ttk.Frame(root)
        top.grid(row=2, sticky="ew", padx=pad, pady=(pad, px(8)))
        ttk.Button(top, text="选择视频…", command=self.choose).pack(side="left")
        self.folder_button = ttk.Button(top, text="选择文件夹…", command=self.choose_folder)
        self.folder_button.pack(side="left", padx=(px(8), 0))
        self.remove_button = ttk.Button(top, text="从列表移除", command=self.remove)
        self.remove_button.pack(side="left", padx=px(8))
        ttk.Button(top, text="打开结果文件夹", command=self.open_folder).pack(side="right")
        self.check_button = ttk.Button(top, text="检查更新", command=lambda: self.check_update(True))
        self.check_button.pack(side="right", padx=px(8))

        middle = ttk.Frame(root)
        middle.grid(row=3, sticky="nsew", padx=pad)
        middle.columnconfigure(0, weight=1)
        middle.rowconfigure(0, weight=1)
        self.table = ttk.Treeview(middle, columns=("folder", "name", "state"), show="headings")
        self.table.heading("folder", text="文件夹", anchor="w")
        self.table.heading("name", text="视频", anchor="w")
        self.table.heading("state", text="状态", anchor="w")
        self.table.column("folder", width=px(230))
        self.table.column("name", width=px(270))
        self.table.column("state", width=px(300))
        bar = ttk.Scrollbar(middle, command=self.table.yview)
        self.table.configure(yscrollcommand=bar.set)
        self.table.grid(sticky="nsew")
        bar.grid(row=0, column=1, sticky="ns")
        self.table.bind("<Double-1>", lambda e: self.open_result())
        self.table.bind("<<TreeviewSelect>>", lambda e: self.refresh())

        options = ttk.Frame(root)
        options.grid(row=4, sticky="ew", padx=pad, pady=px(12))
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
        ttk.Label(options, text="输出格式").grid(row=2, column=0, sticky="w", padx=(0, px(12)), pady=(px(10), 0))
        saved = saved_choices()
        self.form = tk.StringVar(value=saved["输出格式"])
        forms = ttk.Frame(options)
        forms.grid(row=2, column=1, columnspan=2, sticky="w", pady=(px(10), 0))
        for name in FORMS:
            ttk.Radiobutton(forms, text=name, variable=self.form, value=name,
                            command=self.change_form).pack(side="left", padx=(0, px(20)))
        ttk.Label(options, text="Markdown 图片").grid(row=3, column=0, sticky="w", padx=(0, px(12)), pady=(px(10), 0))
        self.picture = tk.StringVar(value=saved["图片"])
        self.size = tk.StringVar(value=saved["图片大小"])
        pictures = ttk.Frame(options)
        pictures.grid(row=3, column=1, columnspan=2, sticky="w", pady=(px(10), 0))
        radio = lambda name, variable: ttk.Radiobutton(pictures, text=name, variable=variable, value=name,
                                                       command=self.change_picture)
        self.show_radios = [radio(name, self.picture) for name in CHOICES["图片"]]
        self.size_radios = [radio(name, self.size) for name in SIZES]
        for button in self.show_radios:
            button.pack(side="left", padx=(0, px(20)))
        ttk.Separator(pictures, orient="vertical").pack(side="left", fill="y", padx=(0, px(20)), pady=px(2))
        for button in self.size_radios:
            button.pack(side="left", padx=(0, px(20)))
        self.change_button = ttk.Button(pictures, text="应用到以前的笔记", command=self.change_notes)
        self.change_button.pack(side="left")

        bottom = ttk.Frame(root)
        bottom.grid(row=5, sticky="ew", padx=pad, pady=(0, pad))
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
        markdown = "md" in FORMS[self.form.get()]
        for button in self.show_radios:
            button.configure(state="normal" if markdown else "disabled")
        for button in self.size_radios:
            button.configure(state="normal" if markdown and self.picture.get() == "显示" else "disabled")
        self.change_button.configure(state="normal" if markdown and not self.changing else "disabled")
        waiting = any(j["state"] in ("waiting", "failed") for j in self.jobs.values())
        if self.updating or not self.ready:
            self.start_button.configure(state="disabled")
        elif self.active and not self.running:
            self.start_button.configure(text="正在停止…", state="disabled")
        else:
            self.start_button.configure(text="停止" if self.running else "开始提取",
                                        state="normal" if self.running or waiting else "disabled")
        picked = [self.jobs[r] for r in self.table.selection()]
        self.open_button.configure(
            state="normal" if len(picked) == 1 and picked[0]["result"] else "disabled")
        self.remove_button.configure(
            state="normal" if any(j["state"] != "running" for j in picked) else "disabled")
        current = next((j for j in self.jobs.values() if j["state"] == "running"), None)
        if current and not (len(picked) == 1 and picked[0]["state"] in ("done", "failed")):
            left = sum(j["state"] == "waiting" for j in self.jobs.values())
            self.note.configure(text=f"{Path(current['path']).name}：{current['message']}"
                                     + (f"，后面还有 {left} 个" if left else ""))
        elif len(picked) == 1:
            self.note.configure(text=picked[0]["message"])
        elif not self.jobs:
            self.note.configure(text="点「选择视频」添加 MP4、FLV 等视频；点「选择文件夹」自动找出里面所有子文件夹的视频。")
        else:
            done, failed = (sum(j["state"] == s for j in self.jobs.values()) for s in ("done", "failed"))
            self.note.configure(text=f"共 {len(self.jobs)} 个视频，已完成 {done} 个"
                                     + (f"，失败 {failed} 个" if failed else ""))

    def update_job(self, row, state, message):
        self.jobs[row].update(state=state, message=message)
        self.table.set(row, "state", message)
        self.refresh()

    def remember(self):
        choices = {"输出格式": self.form.get(), "图片": self.picture.get(), "图片大小": self.size.get()}
        try:
            SETTINGS.write_text(json.dumps(choices, ensure_ascii=False), "utf-8")
        except OSError:
            pass  # 记不住也不影响使用

    def change_form(self):
        self.remember()
        for row, job in self.jobs.items():
            if job["result"] and job["state"] != "running":
                self.settle(row)
        self.refresh()

    def picture_kind(self):
        return SIZES[self.size.get()] if self.picture.get() == "显示" else "hide"

    def change_picture(self):
        self.remember()
        self.refresh()

    def change_notes(self):
        """把以前生成的 Markdown 都改成现在选的图片设置。"""
        self.changing = True
        self.change_button.configure(text="正在修改…")
        self.refresh()
        picture = self.picture_kind()

        def report(n, total):
            if n % 10 == 0:
                self.events.put((None, {"type": "changing", "text": f"正在修改 {n}/{total}…"}))

        def job():
            total, failed = change_pictures(picture, report)
            self.events.put((None, {"type": "changed", "total": total, "failed": failed}))

        threading.Thread(target=job, daemon=True).start()

    def notes_changed(self, event):
        self.changing = False
        self.change_button.configure(text="应用到以前的笔记")
        self.refresh()
        total, failed = event["total"], event["failed"]
        text = f"{total - len(failed)} 份 Markdown 笔记的图片已经改好。" if total else "结果文件夹里还没有 Markdown 笔记。"
        if failed:
            text += f"\n\n有 {len(failed)} 份没有改成，可能正在别的软件里打开，关掉后再试一次：\n" + "\n".join(f.name for f in failed[:8])
        messagebox.showinfo("Markdown 图片", text, parent=self.root)

    def settle(self, row):
        """提取完的视频：要的格式都有了就算完成，缺的等点「开始提取」时补上。"""
        job = self.jobs[row]
        lack = [k for k in FORMS[self.form.get()] if not result_file(job["result"], k).exists()]
        if lack:
            names = {"html": "网页", "md": " Markdown"}
            self.update_job(row, "waiting", f"提取过，点「开始提取」补上{'和'.join(names[k] for k in lack)}")
        else:
            self.update_job(row, "done", job["summary"])

    # ------------------------------------------------------------ 组件和模型

    def prepare(self):
        """在后台检查组件和模型，缺的就下载。这时可以先选视频，准备好了才能提取。"""
        self.setup = "check"
        self.pause.clear()

        def report(text, value=0, state="check"):
            self.events.put((None, {"type": "setup", "text": text, "value": value, "state": state}))

        def job():
            keep_awake(True)  # 只在这个线程里有效，线程结束就恢复
            try:
                components.prepare(report, self.pause.is_set)
                event = {"type": "ready"}
            except components.Paused:
                event = {"type": "setup_stopped", "message": "识别模型还没有下载完，下载完才能开始提取。"}
            except update.UpdateError as e:
                event = {"type": "setup_stopped", "message": str(e)}
            except Exception as e:
                event = {"type": "setup_stopped", "message": f"准备组件时出错：{type(e).__name__}: {e}"}
            self.events.put((None, event))

        threading.Thread(target=job, daemon=True).start()

    def pause_or_prepare(self):
        self.setup_button.configure(state="disabled")
        if self.setup:
            self.pause.set()
        else:
            self.prepare()

    def show_setup(self, event):
        if event["type"] == "ready":
            self.setup = ""
            self.ready = True
            self.setup_panel.grid_remove()
            self.refresh()
            return
        if event["type"] == "setup_stopped":
            self.setup = ""
            self.setup_text.configure(text=event["message"])
            self.setup_button.configure(text="继续", state="normal")
        else:
            self.setup = event["state"]
            self.setup_text.configure(text=event["text"])
            self.setup_button.configure(
                text="暂停", state="normal" if self.setup == "models" and not self.pause.is_set() else "disabled")
            self.setup_meter["value"] = event["value"]
        self.setup_panel.grid()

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
        if self.setup:
            messagebox.showinfo("更新", "正在准备组件和模型。请等完成，或者先点「暂停」，再更新。", parent=self.root)
            return
        self.updating = True
        self.update_button.configure(state="disabled", text="正在更新…")
        self.later_button.configure(state="disabled")
        self.refresh()

        def job():
            try:
                update.install()
                event = {"type": "updated"}
            except update.UpdateError as e:
                event = {"type": "update_failed", "message": str(e)}
            except Exception as e:
                event = {"type": "update_failed", "message": f"更新时出错：{type(e).__name__}: {e}"}
            self.events.put((None, event))

        threading.Thread(target=job, daemon=True).start()

    def update_finished(self, event):
        if event["type"] == "updated":
            chosen = dict.fromkeys(j["top"] or j["path"] for j in self.jobs.values()
                                   if j["state"] in ("waiting", "failed") and (j["top"] or not j["result"]))
            update.restart(chosen)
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
            parent=self.root, title="选择视频",
            filetypes=[("视频文件", " ".join("*" + f for f in FORMATS)), ("所有文件", "*.*")])
        self.add_videos(paths)

    def add_videos(self, paths):
        rows = self.add((p, p.parent.name, None) for p in map(Path, paths))
        if rows:
            self.table.selection_set(rows[-1])
            self.table.see(rows[-1])

    def choose_folder(self):
        folder = filedialog.askdirectory(parent=self.root, title="选择文件夹，里面所有子文件夹的视频都会找出来", mustexist=True)
        if folder:
            self.search(folder)

    def search(self, folder):
        """在后台找，文件很多时窗口也不会卡住。"""
        self.folder_button.configure(state="disabled", text="正在查找…")

        def job():
            self.events.put((None, {"type": "found", "top": str(Path(folder)), "videos": find_videos(folder)}))

        threading.Thread(target=job, daemon=True).start()

    def found(self, event):
        self.folder_button.configure(state="normal", text="选择文件夹…")
        if not event["videos"]:
            messagebox.showinfo("选择文件夹", "这个文件夹和它的子文件夹里没有找到视频。", parent=self.root)
            return
        for row, job in self.jobs.items():
            if job["result"] and job["target"] and not finished(job["result"]):
                job["result"] = None  # 结果被删掉了，重新提取
                self.update_job(row, "waiting", "等待")
        rows = self.add(event["videos"], event["top"])
        self.table.selection_set(())
        if rows:
            self.table.see(rows[-1])
            self.table.see(rows[0])
        self.refresh()

    def add(self, videos, top=None):
        """videos：[(视频, 所在文件夹, 结果文件夹)]，单独选的视频没有定好的结果文件夹。返回新加的行。"""
        active = {j["path"] for j in self.jobs.values() if j["state"] in ("waiting", "running")}
        targets = {j["target"] for j in self.jobs.values() if j["target"]}
        rows = []
        for path, folder, target in videos:
            if target in targets or not target and str(path) in active:
                continue
            result = target if target and finished(target) else None
            row = self.table.insert("", "end", values=(folder, path.name, "等待"))
            self.jobs[row] = {"path": str(path), "state": "waiting", "message": "等待", "result": result,
                              "summary": "以前提取过，双击打开", "top": top, "target": target}
            if result:
                self.settle(row)
            rows.append(row)
        self.refresh()
        return rows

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
        if len(picked) != 1 or not self.jobs[picked[0]]["result"]:
            return
        files = [result_file(self.jobs[picked[0]]["result"], k) for k in (*FORMS[self.form.get()], *KINDS)]
        file = next((f for f in files if f.exists()), None)
        if not file:
            messagebox.showinfo("视频提取", "这份结果已经被移走或删除了。", parent=self.root)
            return
        try:
            os.startfile(file)
        except OSError:  # 电脑上没有能打开 Markdown 的软件，就在文件夹里指给用户看
            subprocess.Popen(f'explorer /select,"{file}"')

    def start_or_stop(self):
        if self.running:
            self.running = False
            self.stop_current()
            self.refresh()
        else:
            try:
                (ROOT / "错误日志.txt").unlink(missing_ok=True)
            except OSError:
                pass  # 正在别的软件里打开，接着往后写就行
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
            keep_awake(False)
            self.refresh()
            return
        keep_awake(True)
        job = self.jobs[row]
        if job["result"] and finished(job["result"]):
            self.active = True
            self.update_job(row, "running", "正在用以前的结果生成…")
            kinds = [k for k in FORMS[self.form.get()] if not result_file(job["result"], k).exists()]
            threading.Thread(target=self.add_form, args=(row, kinds, self.picture_kind()), daemon=True).start()
            return
        job["result"] = None
        self.stop_file = os.path.join(tempfile.gettempdir(), f"video-extract-{os.getpid()}-{row}.stop")
        Path(self.stop_file).unlink(missing_ok=True)
        command = [sys.executable.replace("pythonw.exe", "python.exe"), str(APP / "extract.py"),
                   self.jobs[row]["path"], "--mode", self.mode.get(),
                   "--language", LANGUAGES[self.language.get()], "--area", AREAS[self.area.get()],
                   "--formats", *FORMS[self.form.get()], "--picture", self.picture_kind(),
                   "--stop-file", self.stop_file]
        if self.jobs[row]["target"]:
            command += ["--save-to", str(self.jobs[row]["target"])]
        if not self.ocr.get():
            command.append("--no-ocr")
        # 列表跟着往下走；用户正在看别处时不跳
        if not self.latest or not self.table.exists(self.latest) or self.table.bbox(self.latest):
            self.table.see(row)
        self.latest = row
        self.active = True
        self.meter["value"] = 0
        self.update_job(row, "running", "正在启动…")
        threading.Thread(target=self.work, args=(row, command), daemon=True).start()

    def add_form(self, row, kinds, picture):
        """提取过的视频不用重新识别，在后台用以前的结果写成另一种格式。"""
        folder = self.jobs[row]["result"]
        try:
            save(folder, load(folder), kinds, picture)
            self.events.put((row, {"type": "added"}))
        except (OSError, ValueError, KeyError, TypeError):
            self.events.put((row, {"type": "error", "message": "以前的结果读不出来。请先删掉它的结果文件夹，再重新提取"}))
        self.events.put((row, {"type": "end"}))

    def work(self, row, command):
        """在后台线程里运行 extract.py，把进度放进队列。"""
        finished = False
        try:
            with open(ROOT / "错误日志.txt", "a", encoding="utf-8") as log:
                print(f"\n== {self.jobs[row]['path']}", file=log, flush=True)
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
            elif kind in ("setup", "setup_stopped", "ready"):
                self.show_setup(event)
            elif kind == "found":
                self.found(event)
            elif kind == "changing":
                self.change_button.configure(text=event["text"])
            elif kind == "changed":
                self.notes_changed(event)
            elif kind == "added":
                self.meter["value"] = 1
                self.settle(row)
            elif kind == "progress":
                self.meter["value"] = event["value"]
                self.update_job(row, "running", f"{event['label']}（{event['value']:.0%}）")
            elif kind == "done":
                self.meter["value"] = 1
                self.jobs[row].update(result=Path(event["folder"]), summary=f"完成，共 {event['count']} 句，双击打开")
                self.settle(row)
            elif kind == "stopped":
                self.meter["value"] = 0
                self.update_job(row, "waiting", "已停止，点「开始提取」会重新处理")
            elif kind == "error":
                self.meter["value"] = 0
                self.update_job(row, "failed", event["message"])
            elif kind == "end":
                self.process = None
                self.active = False
                if self.stop_file:
                    Path(self.stop_file).unlink(missing_ok=True)
                    self.stop_file = None
                self.next_job()
        self.root.after(30, self.read_events)

    def close(self):
        if self.updating or self.setup == "packages":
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
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("4563599.VideoExtract")  # 和快捷方式上的一样
    ctypes.windll.kernel32.CreateMutexW(None, False, "VideoExtractRunning")  # 安装和卸载时用来判断软件开着没有
    update.register()
    root = tk.Tk()
    window = Window(root)
    window.prepare()
    window.add_videos(p for p in sys.argv[1:] if Path(p).is_file())
    for folder in filter(os.path.isdir, sys.argv[1:]):
        window.search(folder)
    if "--updated" in sys.argv:
        info = update.current()
        window.show_banner(f"已更新到 {info['version']}：{'；'.join(info['notes'])}", False)
    root.after(1000, window.auto_check)
    threading.Thread(target=refresh_pages, daemon=True).start()
    root.mainloop()


if __name__ == "__main__":
    main()
