"""安装最后一步：确认每个组件和模型都能加载。"""
import os
import tkinter
from pathlib import Path

import numpy as np

os.chdir(Path(__file__).resolve().parent.parent)
from extract import RATE, Listener, find_speech
from ocr import Ocr

find_speech(np.zeros(RATE, np.int16), lambda part: None)
print("  断句模型正常")
Listener("auto")
print("  语音识别模型正常")
ocr = Ocr()
ocr.read(np.full((64, 320, 3), 255, np.uint8))
print("  画面文字识别正常，" + ("使用显卡加速" if ocr.gpu else "使用处理器"))
tkinter.Tcl()
print("  窗口组件正常")
