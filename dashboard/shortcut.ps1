# 给仓库根目录的 LeetGPU.exe 建桌面 + 开始菜单快捷方式。删掉: 加 -Remove。
#   npm run shortcut            (先 npm run build:exe 生成 exe)
#   npm run shortcut -- -Remove
# 仓库挪了位置要重跑一次, 快捷方式记的是绝对路径。
param([switch]$Remove)

$root = Split-Path -Parent $PSScriptRoot
$exe = Join-Path $root "LeetGPU.exe"
$name = "LeetGPU 看板.lnk"
$targets = @(
    (Join-Path ([Environment]::GetFolderPath("Desktop")) $name),
    (Join-Path ([Environment]::GetFolderPath("Programs")) $name)   # 开始菜单
)

if ($Remove) {
    foreach ($t in $targets) {
        if (Test-Path $t) { Remove-Item $t; Write-Output "删了 $t" }
    }
    exit 0
}

if (-not (Test-Path $exe)) {
    Write-Output "没找到 $exe —— 先跑 npm run build:exe"
    exit 1
}

$shell = New-Object -ComObject WScript.Shell
foreach ($t in $targets) {
    $lnk = $shell.CreateShortcut($t)
    $lnk.TargetPath = $exe
    $lnk.WorkingDirectory = $root
    $lnk.IconLocation = "$exe,0"
    $lnk.Description = "LeetGPU 刷题看板"
    $lnk.Save()
    Write-Output "-> $t"
}
