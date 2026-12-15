"""安装最后一步：确认每个组件和模型都能加载。"""
import os
import tkinter
from pathlib import Path

import av
import numpy as np
import sherpa_onnx

os.chdir(Path(__file__).resolve().parent.parent)
from extract import RATE, find_speech, load_ocr

find_speech(np.zeros(RATE, np.int16), lambda part: None)
print("  断句模型正常")
sherpa_onnx.OfflineRecognizer.from_sense_voice(
    model="models/sense_voice.int8.onnx", tokens="models/tokens.txt", use_itn=True)
print("  语音识别模型正常")
load_ocr()(np.full((64, 320, 3), 255, np.uint8))
print("  画面文字识别正常")
tkinter.Tcl()
print("  窗口组件正常")
