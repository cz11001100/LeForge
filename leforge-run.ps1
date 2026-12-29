# 启动 LeForge（代码与环境均来自本仓库）
#
#   .\leforge-run.ps1                  # 默认 http://localhost:8000
#   .\leforge-run.ps1 --dev            # Vite HMR :8080 + uvicorn --reload :8000
#   .\leforge-run.ps1 --stop           # 停掉占用 8000/8080 的旧实例
#
# 首次使用先跑 .\install.ps1。Linux 侧对应的是 leforge-run.sh。
# Windows 不需要 Linux 那套 LD_LIBRARY_PATH / FFmpeg shim：Windows 上不装
# torchcodec，视频解码统一走 PyAV（详见 install.ps1）。

$Root = $PSScriptRoot
$Venv = Join-Path $Root "leforge-env"
$Py   = Join-Path $Venv "Scripts\python.exe"

if (-not (Test-Path $Py)) {
    Write-Host "[ERROR] 未找到虚拟环境：$Venv" -ForegroundColor Red
    Write-Host "        先运行 .\install.ps1" -ForegroundColor Red
    exit 1
}

# 默认环境变量（可在调用前覆盖）：MS6MT 点动与厂商 SDK 路径。
if (-not $env:PALLAS_SDK_PYTHON) {
    $env:PALLAS_SDK_PYTHON = "E:\liqun\111\04 PallasSDK(1)\SDK_V2.1.0_L\Windows_X86\python_2.0.0"
}
if (-not $env:LEFORGE_MS6MT_JOG) { $env:LEFORGE_MS6MT_JOG = "1" }
if (-not $env:LEFORGE_MS6MT_CONTROL) { $env:LEFORGE_MS6MT_CONTROL = "0" }

# 传参给 Python 前先确保工作目录在仓库根，数据集 / 输出目录的相对路径才有可预期含义
Set-Location $Root
& $Py -m leforge.scripts.leforge @args
exit $LASTEXITCODE
