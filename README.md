# 视频提取

选几个视频（MP4、FLV、MKV 等），自动把内容变成「一句话 + 对应画面」的图文笔记，适合拿来学编程课程。

- **讲话内容**：把老师说的话转成一句一句的文字，每句配上当时的画面，画面里的代码也会识别出来，可以复制
- **画面字幕**：视频里本来就有字幕时，按字幕一句一句提取，每句配上对应画面
- 全部在自己电脑上处理，视频不会上传

## 安装

需要：64 位 Windows 10 或 11，约 1.5 GB 空闲空间。安装时要联网（一共下载约 450 MB），装好后不联网也能用。**不需要提前安装 Python。**

### 第 1 步：下载代码

二选一：

**不用 Git**：在本页面点绿色的 **Code → Download ZIP**，然后解压。

**用 Git**：

```powershell
git clone https://github.com/4563599/video.git
```

建议放在路径短一点的地方，比如 `D:\video`。

### 第 2 步：安装

双击 **`安装.bat`**，等它显示「安装完成」。

- 弹出「Windows 已保护你的电脑」时，点 **更多信息 → 仍要运行**
- 中途断网或关掉了窗口，再双击一次就行，会接着装

所有组件都装在这个文件夹里，不会影响电脑上的其他软件。

### 第 3 步：启动

双击 **`启动.bat`**。

## 使用

1. 点「选择视频…」，可以一次选多个
2. 选「文字来源」
   - **讲话内容**：默认选这个。整段视频都是英文时，可以把语言改成「英文」
   - **画面字幕**：视频没有声音，或者字幕比讲话更准时用。字幕在上方就把「字幕位置」改成「顶部」；想提取 PPT、代码等所有文字，选「整个画面」
3. 点「开始提取」
4. 状态变成「完成」后，双击这一行打开结果

### 看结果

结果是一个网页，左边是每句话，点哪句右边就显示哪句的画面。

- 键盘 **↑ ↓** 切换上一句、下一句
- 右上角可以搜索，讲的话和画面里的代码都能搜到
- 点画面可以放大，画面里的代码可以一键复制

每个视频的结果保存在 `结果\视频名\` 文件夹里：

| 文件 | 内容 |
|---|---|
| `index.html` | 图文笔记，双击用浏览器打开 |
| `文字表格.csv` | 时间、文字、图片的对应表，可以用 Excel 打开 |
| `images` | 画面截图 |

想发给别人或换电脑看，把整个 `视频名` 文件夹一起复制过去。

## 常见问题

**安装时模型下载失败**

先多试几次，会接着下载。还是不行，就用浏览器下载下面三个文件，放进 `models` 文件夹，文件名按第一列改好，再双击 `安装.bat`。

| 保存成的文件名 | 下载地址 |
|---|---|
| `sense_voice.int8.onnx` | <https://hf-mirror.com/csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17/resolve/main/model.int8.onnx> |
| `tokens.txt` | <https://hf-mirror.com/csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17/resolve/main/tokens.txt> |
| `silero_vad.onnx` | <https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/silero_vad.onnx> |

**提示「组件装好了，但运行不起来」**

安装[微软运行库](https://aka.ms/vs/17/release/vc_redist.x64.exe)，再双击 `安装.bat`。

**把文件夹换了位置以后打不开**

在新位置双击一次 `安装.bat`。

**处理很慢**

参考：4 核笔记本处理 10 分钟的视频，「讲话内容」大约要 3～4 分钟。去掉「同时识别画面里的代码和文字」的勾选会更快，截图照样有。

**识别有错字**

语音识别不能保证全对，专业词和英文单词更容易错，对照画面里的代码看就行。

**怎么更新、卸载**

更新：用 Git 的话运行 `git pull`；下载 ZIP 的话，用新文件覆盖旧文件。之后都要再双击一次 `安装.bat`。
卸载：删掉整个文件夹。想保留笔记的话，先把 `结果` 文件夹移走。

## 用到的开源项目

[SenseVoice](https://github.com/FunAudioLLM/SenseVoice) 和 [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx)（语音识别）、[RapidOCR](https://github.com/RapidAI/RapidOCR)（画面文字识别）、[PyAV](https://github.com/PyAV-Org/PyAV)（读取视频）、[uv](https://github.com/astral-sh/uv)（安装工具）
