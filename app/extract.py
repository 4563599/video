"""把一个视频变成「一句话 + 对应画面」的图文结果。

由 main.py 以子进程方式启动，每行向标准输出打印一条 JSON 进度。
也可以单独运行：
    runtime\\Scripts\\python.exe app\\extract.py 视频.mp4 --mode speech
"""
import argparse
import csv
import difflib
import json
import os
import re
import sys
import time
import unicodedata
from datetime import datetime
from pathlib import Path

import av
import numpy as np
from PIL import Image

from layout import layout_text, rows_of, split_code
from ocr import Ocr
from pages import KINDS, PICTURES, RESULTS, ROOT, drop_shrunk, result_file, save

RATE = 16000


class UserError(Exception):
    """可以直接显示给用户看的错误。"""


class Stopped(Exception):
    """用户点了停止。"""


def send(kind, **data):
    print(json.dumps({"type": kind, **data}, ensure_ascii=False), flush=True)


class Progress:
    """把一个阶段内的 0~1 换算成总进度，并避免重复输出；顺便检查用户有没有点停止。"""
    stop_file = None
    checked = 0

    def __init__(self, label, begin, end):
        self.label, self.begin, self.end = label, begin, end
        self.last = -1
        self(0)

    def __call__(self, part):
        if Progress.stop_file and time.monotonic() - Progress.checked > 0.3:
            Progress.checked = time.monotonic()
            if os.path.exists(Progress.stop_file):
                raise Stopped
        value = round(self.begin + (self.end - self.begin) * min(max(part, 0), 1), 3)
        if value > self.last:
            self.last = value
            send("progress", label=self.label, value=value)


# ---------------------------------------------------------------- 读取视频

def open_media(path):
    try:
        return av.open(str(path), metadata_errors="ignore")
    except (av.FFmpegError, OSError) as e:
        raise UserError(f"打不开这个视频，文件可能已损坏或被加密（{e.strerror or e}）")


def origin_of(container):
    return (container.start_time or 0) / av.time_base


def decode(container, stream):
    """逐帧解码，跳过损坏的数据。产出 (帧, 已读取的文件比例)。"""
    size = container.size or 0
    part = 0.0
    for packet in container.demux(stream):
        if size > 0 and packet.pos is not None and packet.pos > 0:
            part = packet.pos / size
        try:
            frames = packet.decode()
        except av.error.InvalidDataError:
            continue
        for frame in frames:
            yield frame, part


def read_audio(path, progress):
    """读出整条音轨：16kHz 单声道 int16，下标 0 对应视频的 0 秒。"""
    with open_media(path) as container:
        if not container.streams.audio:
            raise UserError("这个视频没有声音，请把「文字来源」改成「画面字幕」再试")
        stream = container.streams.audio[0]
        origin = origin_of(container)
        resampler = None
        shape = None
        parts, total = [], 0
        for frame, part in decode(container, stream):
            now = (frame.format.name, frame.layout.name, frame.sample_rate)
            if now != shape:
                shape = now
                resampler = av.AudioResampler(format="s16", layout="mono", rate=RATE)
            if frame.time is not None:
                # 音轨中间缺一段时补静音，否则后面的时间会全部提前
                gap = int((frame.time - origin) * RATE) - total
                if gap > RATE * 0.2:
                    parts.append(np.zeros(gap, np.int16))
                    total += gap
            for out in resampler.resample(frame):
                data = out.to_ndarray().reshape(-1)
                parts.append(data)
                total += len(data)
            progress(part)
    if not total:
        raise UserError("读不出这个视频的声音，请把「文字来源」改成「画面字幕」再试")
    return np.concatenate(parts)


def frame_clock(stream, origin):
    """返回取帧时间的函数；没有时间戳的视频按帧率推算。"""
    fps = float(stream.average_rate or 25)
    count = 0

    def clock(frame):
        nonlocal count
        count += 1
        return (count - 1) / fps if frame.time is None else frame.time - origin

    return clock


def frames_at(path, times):
    """按时间从小到大取画面，产出 (序号, 帧)。间隔很大时直接跳转。"""
    with open_media(path) as container:
        if not container.streams.video:
            raise UserError("这个文件里没有画面")
        stream = container.streams.video[0]
        stream.thread_type = "AUTO"
        stream.codec_context.skip_frame = "NONREF"
        origin = origin_of(container)
        clock = frame_clock(stream, origin)
        k, previous, jumped = 0, None, -1
        again = True
        while again and k < len(times):
            again = False
            for frame, _ in decode(container, stream):
                now = clock(frame)
                while k < len(times) and now > times[k]:
                    yield k, previous or frame
                    k += 1
                previous = frame
                if k == len(times):
                    return
                if times[k] - now > 15 and jumped != k and frame.time is not None:
                    jumped = k
                    try:
                        container.seek(int((times[k] + origin) * av.time_base))
                    except av.FFmpegError:
                        continue
                    again = True
                    break
        while k < len(times) and previous is not None:
            yield k, previous
            k += 1


# ---------------------------------------------------------------- 语音转句子

SENTENCE_END = set("。？！?!")
PAUSE = set("，、；,;：:")


def text_size(text):
    """粗略的句子长度：一个汉字算 1，一个英文字母算 0.4。"""
    return sum(1 if unicodedata.east_asian_width(c) in "WF" else 0.4
               for c in text if c.isalnum())


def join_tokens(tokens):
    text = "".join(t for t, _ in tokens).replace("▁", " ")
    return re.sub(r"\s+", " ", text).strip()


def finish_mark(text):
    """从逗号处断开的句子，结尾改成句号。"""
    if text[-1] in "，、；：":
        return text[:-1] + "。"
    return text[:-1] + "." if text[-1] in ",;:" else text


def pause_at(tokens, i):
    """第 i 个标点前后两个字隔了多少秒。"""
    return tokens[i + 1][1] - tokens[i - 1][1] if 0 < i < len(tokens) - 1 else 0


def shorten(group):
    """太长的句子从停顿最久的逗号处切开。"""
    if text_size(join_tokens(group)) <= 45:
        return [group]
    cuts = [i for i, (token, _) in enumerate(group)
            if token.strip("▁ ") in PAUSE and 0.25 * len(group) < i < 0.75 * len(group)]
    if not cuts:
        return [group]
    cut = max(cuts, key=lambda i: pause_at(group, i)) + 1
    return shorten(group[:cut]) + shorten(group[cut:])


def split_tokens(tokens):
    """按标点把识别结果切成完整的句子。"""
    groups, current = [], []
    for i, (token, at) in enumerate(tokens):
        current.append((token, at))
        mark = token.strip("▁ ")
        ends = mark in SENTENCE_END
        if mark == ".":
            following = tokens[i + 1][0] if i + 1 < len(tokens) else " "
            ends = following[:1] in "▁ " or not following[:1].isascii()
        elif mark in PAUSE and pause_at(tokens, i) >= 1:
            # 逗号处停了 1 秒以上，说明上一句其实已经讲完
            ends = text_size(join_tokens(current)) >= 6
        elif mark[-1:].isalnum() and i + 1 < len(tokens) and tokens[i + 1][0].strip("▁ ")[:1].isalnum():
            # 模型有时漏掉标点：停顿后是大写字母开头，或者停了 2 秒以上，也算讲完
            limit = 1 if tokens[i + 1][0].strip("▁ ")[0].isupper() else 2
            ends = tokens[i + 1][1] - at >= limit and text_size(join_tokens(current)) >= 6
        if ends:
            groups.append(current)
            current = []
    if current:
        groups.append(current)
    return [piece for group in groups for piece in shorten(group)]


def find_speech(audio, progress):
    """找出有人说话的区间，单位是采样点。"""
    import sherpa_onnx

    config = sherpa_onnx.VadModelConfig()
    config.silero_vad.model = "models/silero_vad.onnx"
    config.silero_vad.threshold = 0.4
    config.silero_vad.min_silence_duration = 0.3
    config.silero_vad.min_speech_duration = 0.2
    config.silero_vad.max_speech_duration = 15
    config.sample_rate = RATE
    vad = sherpa_onnx.VoiceActivityDetector(config, buffer_size_in_seconds=60)
    found = []

    def collect():
        while not vad.empty():
            segment = vad.front
            found.append((segment.start, segment.start + len(segment.samples)))
            vad.pop()

    step = 512 * 20
    for i in range(0, len(audio), step):
        vad.accept_waveform(audio[i:i + step].astype(np.float32) / 32768)
        collect()
        progress(i / len(audio))
    vad.flush()
    collect()
    return found


WORD = re.compile(r"\s*(?:[A-Za-z0-9_]+(?:[.'+#/:@-]+[A-Za-z0-9_]+)*[+#]*|\S)")
REPEATED = re.compile(r"(.{4,40}?)\1{4,}")


def sounds(text):
    return [c for c in text.lower() if c.isalnum()]


def add_times(text, timed, begin, end):
    """给没有时间的文字配上时间。timed 是另一个模型听出的 [(字, 秒)]，两边对得上的字用它的时间，其余的按比例推算。"""
    heard = [(c, at) for token, at in timed for c in sounds(token)]
    words = [m[0] for m in WORD.finditer(text)]
    letters = [c for word in words for c in sounds(word)]
    known = [(-1, begin)]
    matcher = difflib.SequenceMatcher(None, letters, [c for c, _ in heard], autojunk=False)
    for a, b, size in matcher.get_matching_blocks():
        # 零散的一两个英文字母对上多半是碰巧，不能用
        if size >= 4 or any(not c.isascii() for c in letters[a:a + size]):
            known += [(a + k, heard[b + k][1]) for k in range(size)]
    known.append((len(letters), max(end, known[-1][1])))
    times = np.interp(range(len(letters) + 1), [i for i, _ in known], [at for _, at in known])
    tokens, n = [], 0
    for word in words:
        size = len(sounds(word))
        word = re.sub(r"^\s+", "▁", word)
        # 标点没有声音，时间跟着前一个字
        start, stop = float(times[n if size else max(n - 1, 0)]), float(times[max(n + size - 1, 0)])
        if size >= 4 and word[-1].isalnum():
            # 长单词要说一会儿：最后一个字母单独记时间，后面判断停顿才准
            tokens += [(word[:-1], start), (word[-1], stop)]
        else:
            tokens.append((word, start))
        n += size
    return tokens


class Listener:
    """Qwen3-ASR 听得最准，但不知道每个字在什么时候说的；SenseVoice 很快，用来取时间和核对。"""
    LANGUAGES = {"zh": "Chinese", "en": "English"}

    def __init__(self, language):
        import sherpa_onnx

        threads = max(2, min(8, (os.cpu_count() or 4) // 2))
        self.language = language
        self.timer = sherpa_onnx.OfflineRecognizer.from_sense_voice(
            model="models/sense_voice.int8.onnx", tokens="models/tokens.txt",
            num_threads=threads, language=language, use_itn=True)
        folder = "models/qwen3_asr"
        self.writer = sherpa_onnx.OfflineRecognizer.from_qwen3_asr(
            conv_frontend=f"{folder}/conv_frontend.onnx", encoder=f"{folder}/encoder.int8.onnx",
            decoder=f"{folder}/decoder.int8.onnx", tokenizer=f"{folder}/tokenizer",
            num_threads=threads, max_total_len=1024, max_new_tokens=400)

    @staticmethod
    def decode(recognizer, sound, language=None):
        stream = recognizer.create_stream()
        if language:
            stream.set_option("language", language)
        stream.accept_waveform(RATE, sound)
        recognizer.decode_stream(stream)
        return stream.result

    def __call__(self, sound, offset):
        """返回 [(字或词, 秒)]。"""
        sound = sound.astype(np.float32) / 32768
        result = self.decode(self.timer, sound)
        timed = [(t, offset + at) for t, at in zip(result.tokens, result.timestamps)]
        # 选「自动判断」时由模型自己判断，实测比硬性指定更准
        text = self.decode(self.writer, sound, self.LANGUAGES.get(self.language)).text
        text = re.sub(r"^\s*language [A-Za-z]+<asr_text>", "", text)
        # 大模型偶尔会漏掉一大段，或者不停重复同一句，这时改用另一个模型的结果
        heard = len(sounds("".join(result.tokens)))
        if heard >= 8 and len(sounds(text)) < 0.6 * heard or REPEATED.search(text):
            return timed
        return add_times(text, timed, offset, offset + len(sound) / RATE)


def transcribe(audio, language, progress_vad, progress_asr):
    """返回 [{start, end, text}]，每项是一句话。"""
    segments = find_speech(audio, progress_vad)
    if not segments:
        raise UserError("没有听到说话声，请把「文字来源」改成「画面字幕」再试")
    listen = Listener(language)

    def recognize(begin, end):
        end = min(len(audio), end + int(0.15 * RATE))
        return split_tokens(listen(audio[begin:end], begin / RATE))

    near, longest = 1.0 * RATE, 25 * RATE
    sentences, carry, i = [], None, 0
    while i < len(segments):
        if carry is None:
            # 检测到的开始时间常常偏晚，往前多留半秒，避免丢掉句首的字
            begin = max(segments[i][0] - RATE // 2, segments[i - 1][1] if i else 0)
        else:
            begin = carry
        j = i
        while (j + 1 < len(segments)
               and segments[j + 1][0] - segments[j][1] < near
               and segments[j + 1][1] - begin <= longest):
            j += 1
        end = segments[j][1]
        groups = recognize(begin, end)
        # 因为太长才断开时，最后一句可能只说了一半，留到下一段重新识别
        unfinished = j + 1 < len(segments) and segments[j + 1][0] - segments[j][1] < near
        carry = None
        if unfinished and len(groups) >= 2:
            first = groups.pop()[0][1]
            spoken = [at for token, at in groups[-1] if token.strip("▁ ").isalnum()]
            # 从两句之间的空隙断开，同样留半秒，但不碰到上一句的最后一个字
            carry = int(max(first - 0.5, min(spoken[-1] + 0.25, first) if spoken else 0) * RATE)
            carry = max(begin + 1, carry)
        for n, group in enumerate(groups):
            text = join_tokens(group)
            if not any(c.isalnum() for c in text):
                continue
            if n + 1 < len(groups):
                stop = groups[n + 1][0][1]
            else:
                stop = carry / RATE if carry else end / RATE
            sentences.append({"start": group[0][1], "end": max(stop, group[-1][1]), "text": finish_mark(text)})
        progress_asr(end / len(audio))
        i = j + 1
    return merge_short(sentences)


def merge_short(sentences):
    """「好。」「对吧？」这种很短的话并到相邻的句子里。"""
    merged = []
    for item in sentences:
        last = merged[-1] if merged else None
        if (last and item["start"] - last["end"] < 0.8
                and min(text_size(last["text"]), text_size(item["text"])) < 4
                and text_size(last["text"] + item["text"]) <= 60):
            space = " " if last["text"][-1].isascii() and item["text"][0].isascii() else ""
            last["text"] += space + item["text"]
            last["end"] = item["end"]
        else:
            merged.append(dict(item))
    return merged


# ---------------------------------------------------------------- 画面

def small_gray(frame):
    return frame.reformat(width=640, height=360, format="gray").to_ndarray().astype(np.int16)


def same_picture(a, b):
    return a is not None and int((np.abs(a - b) > 24).sum()) < 6


def save_picture(frame, path):
    image = frame.to_image()
    if image.width > 1920:
        image = image.resize((1920, round(image.height * 1920 / image.width)), Image.LANCZOS)
    image.save(path, quality=88)


def add_pictures(path, sentences, folder, with_ocr, progress):
    """给每句话配上说这句话时的画面。画面没变化时共用一张图。"""
    ocr = Ocr() if with_ocr else None
    # 取每句话靠后的位置：讲到后面时，代码通常已经写出来了
    times = [s["start"] + (s["end"] - s["start"]) * 0.7 for s in sentences]
    last, name, code, screen = None, "", "", ""
    for k, frame in frames_at(path, times):
        gray = small_gray(frame)
        if not same_picture(last, gray):
            last = gray
            name = f"images/{k + 1:04d}.jpg"
            save_picture(frame, folder / name)
            if ocr:
                code, screen = split_code(ocr.read(frame.to_ndarray(format="bgr24")))
        sentences[k].update(image=name, code=code, screen=screen)
        progress((k + 1) / len(sentences))
    if last is None:
        raise UserError("读不出这个视频的画面")


# ---------------------------------------------------------------- 画面字幕模式

AREAS = {"bottom": (0.72, 1.0), "top": (0.0, 0.25), "full": (0.0, 1.0)}


def plain(text):
    return "".join(c for c in text if c.isalnum()).lower()


def alike(a, b, least):
    a, b = plain(a), plain(b)
    if not a or not b:
        return a == b
    return difflib.SequenceMatcher(None, a, b, autojunk=False).ratio() >= least


def read_subtitles(path, area, folder, progress):
    """每半秒看一次画面，文字换了就算新的一句。"""
    ocr = Ocr(strip=area != "full")
    top, bottom = AREAS[area]
    # 字幕识别偶尔错一两个字，放宽一些；整个画面字多，多写一行代码也要算变化
    least = 0.93 if area == "full" else 0.75
    items, current = [], None
    last_gray, last_text = None, ""

    def finish():
        nonlocal current
        if current and len(plain(current["text"])) >= 2:
            number = len(items) + 1
            name = f"images/{number:04d}.jpg"
            save_picture(current.pop("frame"), folder / name)
            current.pop("score")
            items.append({**current, "image": name, "code": "", "screen": ""})
        current = None

    with open_media(path) as container:
        if not container.streams.video:
            raise UserError("这个文件里没有画面")
        stream = container.streams.video[0]
        stream.thread_type = "AUTO"
        stream.codec_context.skip_frame = "NONREF"
        clock = frame_clock(stream, origin_of(container))
        due = 0.0
        for frame, part in decode(container, stream):
            now = clock(frame)
            if now < due:
                continue
            due = now + 0.5
            progress(part)
            gray = small_gray(frame)[int(360 * top):int(360 * bottom)]
            if same_picture(last_gray, gray):
                text, score = last_text, 0
            else:
                image = frame.to_ndarray(format="bgr24")
                height, width = image.shape[:2]
                image = np.ascontiguousarray(image[int(height * top):int(height * bottom)])
                boxes = ocr.read(image, 0.6)
                if area != "full":
                    # 字幕在中间，角落里的水印和时间不要
                    boxes = [b for b in boxes if b[0] < width * 0.55 and b[2] > width * 0.45]
                    text = " ".join(b[4] for row in rows_of(boxes) for b in row)
                else:
                    text = layout_text(boxes)
                score = sum(b[5] for b in boxes) / len(boxes) if boxes else 0
                last_gray, last_text = gray, text
            if current and text and alike(current["text"], text, least):
                current["end"] = now + 0.5
                if score > current["score"]:
                    current.update(text=text, score=score, frame=frame)
                continue
            finish()
            if text:
                current = {"start": now, "end": now + 0.5, "text": text, "score": score, "frame": frame}
        finish()
    if not items:
        raise UserError("画面里没有找到字幕，可以换一个「字幕位置」，或者改用「讲话内容」")
    return items


# ---------------------------------------------------------------- 输出

def clock_text(seconds):
    s = int(seconds)
    return f"{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60:02d}:{s % 60:02d}"


def new_folder(path, place):
    """place：选文件夹时已经定好的位置；单独选的视频按名字新建，重名就加序号。"""
    if place:
        (place / "images").mkdir(parents=True, exist_ok=True)
        return place
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", Path(path).stem).strip(" .")[:60].strip(" .") or "视频"
    folder, n = RESULTS / name, 2
    while folder.exists():
        folder, n = RESULTS / f"{name} ({n})", n + 1
    (folder / "images").mkdir(parents=True)
    return folder


def write_results(path, mode, items, folder, kinds, picture):
    data = {
        "title": Path(path).stem,
        "mode": mode,
        "made": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "items": [{"time": clock_text(i["start"]), "text": i["text"],
                   "image": i["image"], "code": i["code"], "screen": i["screen"]} for i in items],
    }
    with open(folder / "文字表格.csv", "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(["开始", "结束", "文字", "图片", "画面里的代码", "画面里的其他文字"])
        for i in items:
            writer.writerow([clock_text(i["start"]), clock_text(i["end"]), i["text"], i["image"], i["code"], i["screen"]])
    save(folder, data, kinds, picture)  # 最后写：有网页或 Markdown 就说明这个视频做完了


def run(args):
    path = Path(args.video).resolve()
    if not path.is_file():
        raise UserError("找不到这个视频文件")
    place = Path(args.save_to).resolve() if args.save_to else None
    if place and max(len(str(place / "images" / "middle" / "0001.jpg")), len(str(result_file(place, "md")))) > 259:
        raise UserError("文件夹和视频的名字太长，超过了 Windows 的限制。请把软件移到短一点的位置，比如 D:\\video")
    os.chdir(ROOT)  # 模型用相对路径读取，避免中文目录出问题
    folder = None
    try:
        if args.mode == "speech":
            audio = read_audio(path, Progress("读取声音", 0, 0.08))
            items = transcribe(audio, args.language, Progress("查找说话的位置", 0.08, 0.15),
                               Progress("把讲话转成文字", 0.15, 0.5))
            del audio
            folder = new_folder(path, place)
            label = "截图并识别画面文字" if args.ocr else "截图"
            add_pictures(path, items, folder, args.ocr, Progress(label, 0.5, 0.99))
        else:
            folder = new_folder(path, place)
            items = read_subtitles(path, args.area, folder, Progress("读取画面字幕", 0, 0.99))
        write_results(path, args.mode, items, folder, args.formats, args.picture)
    except BaseException:
        if folder:
            remove_unfinished(folder)
        raise
    send("done", folder=str(folder), count=len(items))


def remove_unfinished(folder):
    """只删除本次刚建立、还没完成的结果。"""
    drop_shrunk(folder)
    for picture in (folder / "images").glob("*.jpg"):
        picture.unlink()
    for file in (folder / "文字表格.csv", *(result_file(folder, kind) for kind in KINDS)):
        file.unlink(missing_ok=True)
    try:
        (folder / "images").rmdir()
        while RESULTS in folder.parents:
            folder.rmdir()
            folder = folder.parent
    except OSError:
        pass  # 里面还有别的结果，留着


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("video")
    parser.add_argument("--mode", choices=["speech", "subtitle"], default="speech")
    parser.add_argument("--language", choices=["auto", "zh", "en"], default="auto")
    parser.add_argument("--area", choices=list(AREAS), default="bottom")
    parser.add_argument("--no-ocr", dest="ocr", action="store_false")
    parser.add_argument("--formats", nargs="+", choices=KINDS, default=["html"])
    parser.add_argument("--picture", choices=list(PICTURES), default="big", help="Markdown 里的图片")
    parser.add_argument("--save-to")
    parser.add_argument("--stop-file")
    args = parser.parse_args()
    Progress.stop_file = args.stop_file
    try:
        run(args)
    except Stopped:
        send("stopped")
        return 1
    except UserError as e:
        send("error", message=str(e))
        return 1
    except Exception as e:
        import traceback
        traceback.print_exc()
        send("error", message=f"处理失败：{type(e).__name__}: {e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
