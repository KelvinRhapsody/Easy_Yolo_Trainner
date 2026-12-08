# 一键启动：先自检 Python / 前端依赖，缺了就补装，再打开后端与前端。
$ErrorActionPreference = "Stop"
# PowerShell 7 默认会把外部程序的非 0 退出当成错误。自检就是靠退出码判断缺插件，不能在补装前中断。
if (Get-Variable -Name PSNativeCommandUseErrorActionPreference -ErrorAction SilentlyContinue) {
    $PSNativeCommandUseErrorActionPreference = $false
}

$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Backend = Join-Path $Root "backend"
$Frontend = Join-Path $Root "frontend"
$Requirements = Join-Path $Backend "requirements.txt"
$Checker = Join-Path $Backend "scripts\check_plugins.py"
$VenvPython = Join-Path $Backend ".venv\Scripts\python.exe"

function Write-Step([string]$Message) {
    Write-Host ""
    Write-Host "==> $Message" -ForegroundColor Cyan
}

function Write-Ok([string]$Message) {
    Write-Host "    [OK] $Message" -ForegroundColor Green
}

function Write-Warn([string]$Message) {
    Write-Host "    [注意] $Message" -ForegroundColor Yellow
}

function Write-Bad([string]$Message) {
    Write-Host "    [缺少] $Message" -ForegroundColor Red
}

function Test-Listening([int]$Port) {
    $client = New-Object System.Net.Sockets.TcpClient
    try {
        $result = $client.BeginConnect("127.0.0.1", $Port, $null, $null)
        $connected = $result.AsyncWaitHandle.WaitOne(400, $false)
        if (-not $connected) { return $false }
        $client.EndConnect($result)
        return $true
    } catch {
        return $false
    } finally {
        $client.Close()
    }
}

function Resolve-Python {
    $candidates = @()
    if (Get-Command py -ErrorAction SilentlyContinue) {
        $candidates += @{ File = "py"; Prefix = @("-3") }
    }
    $localPython = Join-Path $env:LOCALAPPDATA "Python\bin\python.exe"
    $localPython3 = Join-Path $env:LOCALAPPDATA "Python\bin\python3.exe"
    foreach ($path in @($localPython, $localPython3)) {
        if (Test-Path $path) {
            $candidates += @{ File = $path; Prefix = @() }
        }
    }
    $python = Get-Command python -ErrorAction SilentlyContinue
    if ($python -and $python.Source -notmatch "WindowsApps") {
        $candidates += @{ File = $python.Source; Prefix = @() }
    }

    foreach ($item in $candidates) {
        & $item.File @($item.Prefix) -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)"
        if ($LASTEXITCODE -eq 0) { return $item }
    }
    return $null
}

function Test-CommandOk([string]$Name) {
    $command = Get-Command $Name -ErrorAction SilentlyContinue
    if (-not $command) { return $false }
    if ($command.Source -match "WindowsApps") {
        & $Name -v 1>$null 2>$null
        return $LASTEXITCODE -eq 0
    }
    return $true
}

Write-Host "YOLO 标注训练平台 · 启动自检" -ForegroundColor White
Write-Step "检查 Python"
$python = Resolve-Python
if (-not $python) {
    Write-Bad "找不到 Python 3.10 或以上。请安装后再双击 start.bat。"
    throw "缺少 Python"
}
& $python.File @($python.Prefix) -c "import sys; print(sys.version.split()[0])"
Write-Ok "Python 可用"

Write-Step "检查 Node.js"
if (-not (Test-CommandOk "node") -or -not (Test-CommandOk "npm")) {
    Write-Bad "找不到可用的 Node.js / npm。请安装 Node.js 18 或以上。"
    throw "缺少 Node.js"
}
$nodeVersion = (& node -v).Trim()
Write-Ok "Node $nodeVersion"

Write-Step "检查后端插件"
if (-not (Test-Path $VenvPython)) {
    Write-Warn "还没有虚拟环境，正在建立 backend\.venv"
    & $python.File @($python.Prefix) -m venv (Join-Path $Backend ".venv")
    if ($LASTEXITCODE -ne 0) { throw "建立虚拟环境失败" }
}

& $VenvPython -c "import sys"
if ($LASTEXITCODE -ne 0) {
    throw "虚拟环境无法执行。请删除 backend\.venv 后重新双击 start.bat。"
}

$pluginReport = & $VenvPython $Checker
$pluginReport | ForEach-Object { Write-Host "    $_" }
if ($LASTEXITCODE -ne 0) {
    Write-Warn "有插件缺失，正在用 requirements.txt 补装。首次会下载 PyTorch，可能要几分钟。"
    & $VenvPython -m pip install -r $Requirements
    if ($LASTEXITCODE -ne 0) { throw "pip install 失败，插件没有补齐。" }
    Write-Step "再次检查后端插件"
    $pluginReport = & $VenvPython $Checker
    $pluginReport | ForEach-Object { Write-Host "    $_" }
    if ($LASTEXITCODE -ne 0) { throw "安装后仍有插件缺失，请看上面的 MISSING 行。" }
}
Write-Ok "后端插件齐全"

Write-Step "检查前端插件"
$frontendPackages = @("next", "react", "react-dom", "typescript")
$missingFrontend = @()
foreach ($package in $frontendPackages) {
    $manifest = Join-Path $Frontend "node_modules\$package\package.json"
    if (-not (Test-Path $manifest)) { $missingFrontend += $package }
}
if ($missingFrontend.Count -gt 0) {
    Write-Warn ("缺少 " + ($missingFrontend -join ", ") + "，正在 npm install")
    Push-Location $Frontend
    try {
        & npm install
        if ($LASTEXITCODE -ne 0) { throw "npm install 失败" }
    } finally {
        Pop-Location
    }
    $missingFrontend = @()
    foreach ($package in $frontendPackages) {
        $manifest = Join-Path $Frontend "node_modules\$package\package.json"
        if (-not (Test-Path $manifest)) { $missingFrontend += $package }
    }
    if ($missingFrontend.Count -gt 0) {
        throw ("npm install 后仍缺少: " + ($missingFrontend -join ", "))
    }
}
Write-Ok "前端插件齐全"

Write-Step "检查 FFmpeg（可选）"
$ffmpeg = Get-Command ffmpeg -ErrorAction SilentlyContinue
if ($ffmpeg) {
    Write-Ok "FFmpeg 可用，固定 FPS 抽帧会优先用它"
} else {
    Write-Warn "未安装 FFmpeg。抽帧会改用 OpenCV。若要补上：winget install Gyan.FFmpeg"
}

Write-Step "启动服务"
$backendCommand = "Set-Location -LiteralPath '$Backend'; & '$VenvPython' run.py"
$frontendCommand = "Set-Location -LiteralPath '$Frontend'; npm run dev"

if (Test-Listening 8000) {
    Write-Warn "8000 端口已有服务，不再重复启动后端"
} else {
    Start-Process -FilePath "powershell.exe" -ArgumentList @("-NoExit", "-NoProfile", "-Command", $backendCommand)
    Write-Ok "后端窗口已打开"
}

if (Test-Listening 3000) {
    Write-Warn "3000 端口已有服务，不再重复启动前端"
} else {
    Start-Process -FilePath "powershell.exe" -ArgumentList @("-NoExit", "-NoProfile", "-Command", $frontendCommand)
    Write-Ok "前端窗口已打开"
}

Write-Step "等待接口就绪"
$health = $null
$deadline = (Get-Date).AddSeconds(40)
while ((Get-Date) -lt $deadline) {
    try {
        $health = Invoke-RestMethod -Uri "http://127.0.0.1:8000/api/health" -TimeoutSec 2
        break
    } catch {
        Start-Sleep -Seconds 1
    }
}
if (-not $health) {
    Write-Warn "后端 40 秒内没有回应。请看后端窗口里的报错。"
} else {
    Write-Ok ("OpenCV=" + $health.modules.cv2 + "  Ultralytics=" + $health.modules.ultralytics + "  ONNX=" + $health.modules.onnx + "  FFmpeg=" + $health.ffmpeg)
    $stillMissing = @()
    foreach ($name in @("cv2", "ultralytics", "onnx")) {
        if (-not $health.modules.$name) { $stillMissing += $name }
    }
    if ($stillMissing.Count -gt 0) {
        throw ("服务起来了，但这些插件仍不可用: " + ($stillMissing -join ", "))
    }
}

$frontendReady = $false
$deadline = (Get-Date).AddSeconds(40)
while ((Get-Date) -lt $deadline) {
    if (Test-Listening 3000) { $frontendReady = $true; break }
    Start-Sleep -Seconds 1
}
if ($frontendReady) {
    Write-Ok "前端 http://localhost:3000"
    Start-Process "http://localhost:3000"
} else {
    Write-Warn "前端 40 秒内没有监听 3000。请看前端窗口里的报错。"
}

Write-Host ""
Write-Host "后端文件 http://127.0.0.1:8000/docs" -ForegroundColor White
Write-Host "服务在另外两个窗口。这个窗口可以关掉。" -ForegroundColor White
