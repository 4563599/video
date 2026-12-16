# 视频提取

选几个视频（MP4、FLV、MKV 等），或者选一整个课程文件夹，自动把内容变成「一句话 + 对应画面」的图文笔记，适合拿来学编程课程。

- **讲话内容**：把老师说的话转成一句一句的文字，每句配上当时的画面。中文里夹着英文术语也能听准
- **画面字幕**：视频里本来就有字幕时，按字幕一句一句提取，每句配上对应画面
- **画面里的代码**：按原来的缩进排好，去掉行号，可以直接复制
- **两种输出格式**：网页，或者能放进 Typora、Obsidian 等笔记软件的 Markdown
- 全部在自己电脑上处理，视频不会上传

## 安装

需要：64 位 Windows 10 或 11，约 2.5 GB 空闲空间。安装时要联网（一共下载约 1.6 GB），装好后不联网也能用。**不需要提前安装 Python。**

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
- 已经有一台装好的电脑时，可以把它的 `models` 文件夹先复制过来再安装，能少下载 1.4 GB

所有组件都装在这个文件夹里，不会影响电脑上的其他软件。

### 第 3 步：启动

双击 **`启动.bat`**。

## 使用

1. 点「选择视频…」，可以一次选多个；或者点「选择文件夹…」，自动找出里面所有子文件夹的视频
2. 选「文字来源」
   - **讲话内容**：默认选这个。整段视频都是英文时，可以把语言改成「英文」
   - **画面字幕**：视频没有声音，或者字幕比讲话更准时用。字幕在上方就把「字幕位置」改成「顶部」；想提取 PPT、代码等所有文字，选「整个画面」
3. 选「输出格式」：网页、Markdown，或者两种都要。软件会记住你的选择
4. 点「开始提取」
5. 状态变成「完成」后，双击这一行打开结果

### 处理整个课程文件夹

点「选择文件夹…」选最外层的大文件夹，里面每一层的视频都会按原来的顺序列出来。不想处理的，选中后点「从列表移除」（按住 Shift 可以一次选多个），再点「开始提取」。

结果的文件夹名字和层级与原来一样，每个视频变成一个同名的文件夹：

```text
原来：C:\0312.Kotlin零基础到进阶实战\03.kotlin基础\第1节.mp4
结果：结果\0312.Kotlin零基础到进阶实战\03.kotlin基础\第1节\index.html
```

- **可以分几次做完**：中途停止、关掉软件都没关系，下次再选同一个大文件夹，做过的会自动跳过
- 想重新提取某个视频，先删掉它的结果文件夹，再选一次大文件夹
- 某个视频失败了不影响后面的，全部做完后再点「开始提取」会重试失败的
- 处理时电脑不会自动睡眠，屏幕可以关；笔记本合上盖子仍然会睡眠

### 看结果

选网页时，左边是每句话，点哪句，右边就显示当时画面里的代码和文字。

- 图片默认不显示，点「**查看画面**」打开。上方可以选「**小图**」或「**大图**」，选一次就会记住；再点图片可以全屏看
- 编辑器里有行号时，代码会单独显示，菜单、文件列表这些收在「画面里的其他文字」里
- 键盘 **↑ ↓** 切换上一句、下一句
- 右上角可以搜索，讲的话和画面里的代码都能搜到
- 点「复制」可以复制画面里的代码

选 Markdown 时，每段是时间、当时讲的话、画面截图和画面里的代码。画面没有变化的几句话会放在一起，共用一张图。菜单、文件列表这些画面上的其他文字不放进来，需要时看 `文字表格.csv`。

**以前提取过的视频想换格式**：选好「输出格式」，再选一次原来的大文件夹，点「开始提取」。软件会用以前的结果直接生成，不用重新识别。

单独选的视频，结果保存在 `结果\视频名\` 文件夹里。每份结果有：

| 文件 | 内容 |
|---|---|
| `index.html` | 网页格式的图文笔记，双击用浏览器打开 |
| `视频名.md` | Markdown 格式的图文笔记，图片在 `images` 里，移动时要一起带上 |
| `文字表格.csv` | 时间、文字、图片、代码的对应表，可以用 Excel 打开 |
| `images` | 画面截图 |

想发给别人或换电脑看，把整个 `视频名` 文件夹一起复制过去。

## 更新

打开软件时会自动检查新版本，也可以随时点右上角的「检查更新」。有新版本时窗口上方会出现提示，点「**立即更新**」，软件会自己下载、替换并重新打开。已经提取的结果不受影响。

- 更新要能连上 GitHub，连不上时软件照常能用
- 视频正在处理时，要等处理完或先点「停止」才能更新
- 个别版本会更新识别组件，这时会多弹出一个安装窗口，等它装完会自动打开软件
- **1.0.0 没有这个功能**（窗口标题上没有版本号就是 1.0.0）：要先手动更新一次。重新下载 ZIP，用里面的文件覆盖旧文件，再双击 `安装.bat`
- 更新后软件打不开时，也用上面的方法手动覆盖一次

## 常见问题

**安装时模型下载失败**

先多试几次，会接着下载。还是不行，就用浏览器或迅雷下载下面的文件，放进 `models` 文件夹，文件名按第一列改好，再双击 `安装.bat`，它会检查文件并补齐剩下的小文件。

| 保存到 `models` 里的位置 | 大小 | 下载地址 |
|---|---|---|
| `qwen3_asr\decoder.int8.onnx` | 756 MB | <https://www.modelscope.cn/models/zengshuishui/Qwen3-ASR-onnx/resolve/master/model_0.6B/decoder.int8.onnx> |
| `qwen3_asr\encoder.int8.onnx` | 182 MB | <https://www.modelscope.cn/models/zengshuishui/Qwen3-ASR-onnx/resolve/master/model_0.6B/encoder.int8.onnx> |
| `qwen3_asr\conv_frontend.onnx` | 44 MB | <https://www.modelscope.cn/models/zengshuishui/Qwen3-ASR-onnx/resolve/master/model_0.6B/conv_frontend.onnx> |
| `sense_voice.int8.onnx` | 239 MB | <https://hf-mirror.com/csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17/resolve/main/model.int8.onnx> |
| `ocr_rec.onnx` | 77 MB | <https://www.modelscope.cn/models/RapidAI/RapidOCR/resolve/v3.10.1/onnx/PP-OCRv6/rec/PP-OCRv6_rec_medium.onnx> |
| `ocr_det.onnx` | 62 MB | <https://www.modelscope.cn/models/RapidAI/RapidOCR/resolve/v3.10.1/onnx/PP-OCRv6/det/PP-OCRv6_det_medium.onnx> |
| `silero_vad.onnx` | 1 MB | <https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/silero_vad.onnx> |

**提示「组件装好了，但运行不起来」**

安装[微软运行库](https://aka.ms/vs/17/release/vc_redist.x64.exe)，再双击 `安装.bat`。

**把文件夹换了位置以后打不开**

在新位置双击一次 `安装.bat`。

**处理很慢**

参考：4 核笔记本处理 2 分钟的视频，「讲话内容」大约要 1 分半；电脑越好越快。识别画面会自动使用显卡（DirectX 12），不用设置；显卡用不了时改用处理器，结果一样，但会慢不少。去掉「同时识别画面里的代码和文字」的勾选会更快，截图照样有。

**识别有错字**

语音和代码识别都不能保证全对。读音相近的英文单词（比如 git 和 get）、代码里的 `l` 和 `1`、引号这类小符号最容易错，复制代码后先检查一遍，拿不准就点「查看画面」对照。

**怎么卸载**

删掉整个文件夹。想保留笔记的话，先把 `结果` 文件夹移走。

## 发布新版本

只在开发的电脑上用，下载的 ZIP 里没有这个工具。改完代码后，在用 Git 下载的文件夹里双击 **`发布新版本.bat`**，写上更新了什么，确认后会自动检查代码、增加版本号并上传。其他电脑下次打开软件时就会收到更新提示。

## 用到的开源项目

[Qwen3-ASR](https://github.com/QwenLM/Qwen3-ASR)、[SenseVoice](https://github.com/FunAudioLLM/SenseVoice) 和 [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx)（语音识别）、[PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR) 和 [RapidOCR](https://github.com/RapidAI/RapidOCR)（画面文字识别）、[PyAV](https://github.com/PyAV-Org/PyAV)（读取视频）、[uv](https://github.com/astral-sh/uv)（安装工具）
