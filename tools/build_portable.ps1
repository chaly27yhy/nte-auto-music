#Requires -Version 5.1
param(
    [string]$Python = 'python'
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$pythonExe = (Get-Command -Name $Python -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
$name = 'NTE-Auto-Music'
$stage = Join-Path $root 'build\portable'
$package = Join-Path $stage $name
$dist = Join-Path $root 'dist'
$zipName = "$name-win64.zip"
$zip = Join-Path $dist $zipName

# 使用指定环境，不安装依赖。重新构建只清理 build 下的临时产物。
& $pythonExe -c "import sysconfig, tkinter, PyInstaller, sys; sys.exit(0 if sysconfig.get_platform() == 'win-amd64' else 1)"
if ($LASTEXITCODE -ne 0) {
    throw '请使用带 Tk 和 PyInstaller 的 Windows x64 Python，推荐 Python 3.12。'
}
& $pythonExe -m PyInstaller --noconfirm --distpath $stage --workpath (Join-Path $root 'build') (Join-Path $root "$name.spec")
if ($LASTEXITCODE -ne 0) { throw "PyInstaller 构建失败，退出码 $LASTEXITCODE" }

foreach ($file in @('README.md', 'LICENSE')) {
    Copy-Item -LiteralPath (Join-Path $root $file) -Destination $package
}
$docs = Join-Path $package 'docs'
New-Item -Path $docs -ItemType Directory -Force | Out-Null
foreach ($file in @('quickstart.md', 'guide.md', 'troubleshooting.md')) {
    Copy-Item -LiteralPath (Join-Path $root "docs\$file") -Destination $docs
}
foreach ($file in @('piano-gui.png', 'guitar-gui.png')) {
    $source = Join-Path $root "docs\screenshots\$file"
    if (Test-Path -LiteralPath $source -PathType Leaf) {
        $screenshots = Join-Path $docs 'screenshots'
        New-Item -Path $screenshots -ItemType Directory -Force | Out-Null
        Copy-Item -LiteralPath $source -Destination $screenshots
    }
}

# 批处理正文只用 ASCII。%~dp0 指向批处理文件所在目录，支持空格和中文路径。
foreach ($entry in @{'启动钢琴界面.bat' = '--piano'; '启动吉他界面.bat' = '--guitar'}.GetEnumerator()) {
    $command = 'start "" "%~dp0NTE-Auto-Music.exe" ' + $entry.Value
    [IO.File]::WriteAllText((Join-Path $package $entry.Key), "@echo off`r`n$command`r`n", [Text.Encoding]::ASCII)
}

if (-not (Test-Path -LiteralPath (Join-Path $package "$name.exe") -PathType Leaf) -or
    -not (Test-Path -LiteralPath (Join-Path $package '_internal') -PathType Container)) {
    throw '缺少 EXE 或 _internal，请检查 PyInstaller 输出。'
}
# 在压缩前检查整个暂存目录，示例和本机校准都不得进入便携包。
$calibration = Join-Path $package 'guitar\chords.json'
$configs = @(Get-ChildItem -LiteralPath $package -Filter 'chords*.json' -Recurse -File -Force)
if ($configs.Count -ne 1 -or $configs[0].FullName -ne $calibration -or
    [IO.File]::ReadAllText($calibration) -cnotmatch '^\s*\{\s*"pages"\s*:\s*\{\s*\}\s*\}\s*$') {
    throw '便携包只能包含空白的 guitar\chords.json，请检查校准文件。'
}
New-Item -Path $dist -ItemType Directory -Force | Out-Null
& $pythonExe -m zipfile -c $zip $package
if ($LASTEXITCODE -ne 0) { throw "压缩失败，退出码 $LASTEXITCODE" }
$sha256 = (Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash.ToLowerInvariant()
[IO.File]::WriteAllText((Join-Path $dist 'SHA256SUMS.txt'), "$sha256  $zipName`n", [Text.Encoding]::ASCII)
Write-Host "已生成 $zip"
Write-Host "$sha256  $zipName"
