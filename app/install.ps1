# 安装「视频提取」需要的组件，全部放在软件自己的文件夹里，不改动系统。
# 可以重复运行：已经装好的部分会跳过，下载中断后会接着下。
$ErrorActionPreference = 'Stop'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$root = Split-Path -Parent $PSScriptRoot
$tools = Join-Path $root 'tools'
$models = Join-Path $root 'models'
$python = Join-Path $root 'runtime\Scripts\python.exe'
$ready = Join-Path $root 'runtime\installed.txt'
Set-Location -LiteralPath $root

function Get-Verified($path, $sha256, $urls) {
    if ((Test-Path -LiteralPath $path) -and (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash -eq $sha256) {
        Write-Host '  已经有了，跳过'
        return
    }
    $part = "$path.part"
    foreach ($url in $urls) {
        Write-Host "  $url"
        & "$env:SystemRoot\System32\curl.exe" --fail --location --retry 3 --connect-timeout 20 --continue-at - --progress-bar --output $part $url
        if ($LASTEXITCODE -eq 0 -and (Get-FileHash -LiteralPath $part -Algorithm SHA256).Hash -eq $sha256) {
            Move-Item -LiteralPath $part -Destination $path -Force
            return
        }
        if ($LASTEXITCODE -eq 0 -and (Test-Path -LiteralPath $part)) {
            Write-Host '  文件不完整，换一个地址重新下载'
            Remove-Item -LiteralPath $part
        }
    }
    throw "下载失败：$(Split-Path -Leaf $path)。请检查网络后重新运行「安装.bat」，会接着下载。"
}

function Invoke-Uv {
    & (Join-Path $tools 'uv.exe') @args
    if ($LASTEXITCODE -ne 0) { throw "这一步没有成功：uv $args" }
}

try {
    if (-not [Environment]::Is64BitOperatingSystem) { throw '需要 64 位的 Windows 10 或 Windows 11。' }
    New-Item -ItemType Directory -Force $tools, $models | Out-Null
    if (Test-Path -LiteralPath $ready) { Remove-Item -LiteralPath $ready }

    Write-Host "`n[1/5] 下载安装工具 uv（约 16 MB）"
    $zip = Join-Path $tools 'uv.zip'
    Get-Verified $zip 'acd56d3aa1f34368c52f7f5d3230abdf3e17f43247c396c0096821f5219b5c6c' @(
        'https://github.com/astral-sh/uv/releases/download/0.13.15/uv-x86_64-pc-windows-msvc.zip')
    Expand-Archive -LiteralPath $zip -DestinationPath $tools -Force

    Write-Host "`n[2/5] 准备 Python 3.11"
    $env:UV_PYTHON_INSTALL_DIR = Join-Path $root 'python'
    $env:UV_PYTHON_INSTALL_REGISTRY = '0'
    $env:UV_PYTHON_INSTALL_BIN = '0'
    $env:UV_CACHE_DIR = Join-Path $tools 'cache'
    $works = $false
    if (Test-Path -LiteralPath $python) {
        # 文件夹搬过位置时，旧的环境会打不开，需要重建
        $works = (Start-Process -FilePath $python -ArgumentList '-c', 'pass' -WindowStyle Hidden -Wait -PassThru).ExitCode -eq 0
    }
    if ($works) {
        Write-Host '  已经有了，跳过'
    } else {
        Invoke-Uv venv runtime --python 3.11 --managed-python --clear
    }

    Write-Host "`n[3/5] 安装识别组件（约 180 MB）"
    # sync 会同时卸掉清单里没有的旧组件，避免新旧两个版本冲突
    $done = $false
    foreach ($index in 'https://pypi.org/simple/', 'https://pypi.tuna.tsinghua.edu.cn/simple/') {
        Write-Host "  $index"
        & (Join-Path $tools 'uv.exe') pip sync --python $python --only-binary :all: --index-url $index app\requirements.txt
        if ($LASTEXITCODE -eq 0) { $done = $true; break }
    }
    if (-not $done) { throw '识别组件没有装上。请检查网络后重新运行「安装.bat」。' }

    Write-Host "`n[4/5] 下载识别模型（约 1.4 GB，已经有的会跳过）"
    $name = 'csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17/resolve/main'
    Get-Verified (Join-Path $models 'sense_voice.int8.onnx') 'c71f0ce00bec95b07744e116345e33d8cbbe08cef896382cf907bf4b51a2cd51' @(
        "https://huggingface.co/$name/model.int8.onnx", "https://hf-mirror.com/$name/model.int8.onnx")
    Get-Verified (Join-Path $models 'tokens.txt') 'f449eb28dc567533d7fa59be34e2abca8784f771850c78a47fb731a31429a1dc' @(
        "https://huggingface.co/$name/tokens.txt", "https://hf-mirror.com/$name/tokens.txt")
    Get-Verified (Join-Path $models 'silero_vad.onnx') '9e2449e1087496d8d4caba907f23e0bd3f78d91fa552479bb9c23ac09cbb1fd6' @(
        'https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/silero_vad.onnx')

    # 中文语音识别：Qwen3-ASR 0.6B
    New-Item -ItemType Directory -Force (Join-Path $models 'qwen3_asr\tokenizer') | Out-Null
    $scope = 'https://www.modelscope.cn/models/zengshuishui/Qwen3-ASR-onnx/resolve/master'
    $name = 'csukuangfj2/sherpa-onnx-qwen3-asr-0.6B-int8-2026-03-25/resolve/main'
    $files = [ordered]@{
        'conv_frontend.onnx' = 'd22dc4423e0940e49884e903d2ea2f7e5567c14fc1aed97e4e26d6b8f208ef9e'
        'encoder.int8.onnx' = '60748d3e6744a57c9c91e1b17424a6c2990567e8adceb0783940c03ed98fa9d9'
        'decoder.int8.onnx' = '4f6885be5959ae26af3089d38ee7972c5fafbeeb1cf8d5e76eab6d8b61ca5771'
        'tokenizer/merges.txt' = '8831e4f1a044471340f7c0a83d7bd71306a5b867e95fd870f74d0c5308a904d5'
        'tokenizer/tokenizer_config.json' = '4942d005604266809309cabc9f4e9cb89ce855d59b14681fdc0e1cc62ea26c4c'
        'tokenizer/vocab.json' = 'ca10d7e9fb3ed18575dd1e277a2579c16d108e32f27439684afa0e10b1440910'
    }
    foreach ($file in $files.Keys) {
        $first = if ($file -like 'tokenizer/*') { "$scope/$file" } else { "$scope/model_0.6B/$file" }
        Get-Verified (Join-Path $models "qwen3_asr\$($file.Replace('/', '\'))") $files[$file] @(
            $first, "https://hf-mirror.com/$name/$file", "https://huggingface.co/$name/$file")
    }

    # 画面文字和代码识别：PP-OCRv6 中号
    $scope = 'https://www.modelscope.cn/models/RapidAI/RapidOCR/resolve'
    Get-Verified (Join-Path $models 'ocr_det.onnx') '92078b7355007ccfffcd4c8cd441a3afd4538904d06881b29a155e1e679907c2' @(
        "$scope/v3.10.1/onnx/PP-OCRv6/det/PP-OCRv6_det_medium.onnx", "$scope/master/onnx/PP-OCRv6/det/PP-OCRv6_det_medium.onnx")
    Get-Verified (Join-Path $models 'ocr_rec.onnx') 'eef444829dbbe18d7fea59a3f6eb75647518d2b3a9568d27c92e42940204894b' @(
        "$scope/v3.10.1/onnx/PP-OCRv6/rec/PP-OCRv6_rec_medium.onnx", "$scope/master/onnx/PP-OCRv6/rec/PP-OCRv6_rec_medium.onnx")

    Write-Host "`n[5/5] 检查能不能正常运行"
    & $python app\check.py
    if ($LASTEXITCODE -ne 0) {
        throw "组件装好了，但运行不起来。多半是缺少微软运行库，请安装后重新运行「安装.bat」：`n  https://aka.ms/vs/17/release/vc_redist.x64.exe"
    }

    $cache = Join-Path $tools 'cache'
    if (Test-Path -LiteralPath $cache) { Remove-Item -LiteralPath $cache -Recurse -Force }
    Set-Content -LiteralPath $ready -Value (Get-Date -Format 'yyyy-MM-dd HH:mm') -Encoding ASCII
    Write-Host "`n安装完成。以后双击「启动.bat」就能使用。" -ForegroundColor Green
    exit 0
} catch {
    Write-Host "`n安装没有完成：$($_.Exception.Message)" -ForegroundColor Red
    exit 1
}
