$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Project = Split-Path -Parent (Split-Path -Parent $Root)
$Candidates = @(
    (Join-Path $Project "backend\.venv\Scripts\python.exe"),
    (Join-Path $Root "..\..\backend\.venv\Scripts\python.exe")
)

function Resolve-Python {
    foreach ($candidate in $Candidates) {
        if (Test-Path $candidate) { return $candidate }
    }
    $py = Get-Command py -ErrorAction SilentlyContinue
    if ($py) { return "py" }
    $python = Get-Command python -ErrorAction SilentlyContinue
    if ($python) { return "python" }
    throw "找不到 Python。请先安装 Python 3.10+，或先运行原项目的 start.bat 生成虚拟环境。"
}

$Python = Resolve-Python
Set-Location $Root
Write-Host "Starting DatasetMergeTool with $Python"
if ($Python -eq "py") {
    & py -3 server.py
} else {
    & $Python server.py
}
