# 重新打包 dist\music-listen.exe（WinForms + WebView2 外壳，内嵌 node 后端）。
#
# 两步：
#   1. pkg 把 music_listen_exe.js 打成 dist\music-listen-cli.exe（Node 24 运行时 + 代码 + netease-api）
#   2. csc 把 client\Program.cs 编成 dist\music-listen.exe，并把上一步的 exe 作为资源 backend.exe 嵌进去
#
# 用法（在 music-listen 目录）:
#   powershell -ExecutionPolicy Bypass -File build.ps1
#
# 需要: Node 22+（本机 D:\APP\nodejs\node.exe 会优先用）、.NET Framework 4.x 的 csc
# （VS BuildTools 的 Roslyn csc 或 C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe）、
# pkg（npx 缓存里已有的 @yao-pkg/pkg，否则调用 npx --yes @yao-pkg/pkg@6.27.0，需要联网）。
# 首次打包 pkg 会下载 node24-win-x64 基础包（约 90MB，缓存在 ~\.pkg-cache）。

$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
Set-Location $root

function Find-Node {
    $local = 'D:\APP\nodejs\node.exe'
    if (Test-Path $local) { return $local }
    $cmd = Get-Command node -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    throw '找不到 node.exe'
}

function Find-Csc {
    $candidates = @(
        'C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools\MSBuild\Current\Bin\Roslyn\csc.exe',
        'C:\Program Files\Microsoft Visual Studio\2022\Community\MSBuild\Current\Bin\Roslyn\csc.exe',
        'C:\Program Files\Microsoft Visual Studio\2022\BuildTools\MSBuild\Current\Bin\Roslyn\csc.exe',
        'C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe'
    )
    foreach ($c in $candidates) { if (Test-Path $c) { return $c } }
    throw '找不到 csc.exe（需要 .NET Framework 4.x 或 VS BuildTools）'
}

function Find-Pkg {
    $hits = Get-ChildItem (Join-Path $env:LOCALAPPDATA 'npm-cache\_npx') -Directory -ErrorAction SilentlyContinue |
        ForEach-Object { Join-Path $_.FullName 'node_modules\@yao-pkg\pkg\lib-es5\bin.js' } |
        Where-Object { Test-Path $_ }
    if ($hits) { return @{ Node = @($hits)[0] } }
    return $null
}

$node = Find-Node
$csc = Find-Csc
$fx = 'C:\Windows\Microsoft.NET\Framework64\v4.0.30319'
foreach ($dll in @('System.dll', 'System.Core.dll', 'System.Drawing.dll', 'System.Windows.Forms.dll')) {
    if (-not (Test-Path (Join-Path $fx $dll))) { throw "缺少 .NET Framework 程序集: $dll" }
}
foreach ($f in @('client\Program.cs', 'client\app.manifest', 'client\app.ico', 'client\sdk\Microsoft.Web.WebView2.Core.dll',
                 'client\sdk\Microsoft.Web.WebView2.WinForms.dll', 'client\sdk\WebView2Loader.dll',
                 'music_listen_exe.js', 'pkg.config.json')) {
    if (-not (Test-Path $f)) { throw "缺少文件: $f" }
}

# 外壳在跑的时候两个 exe 都锁着，先确认没有进程占用
$busy = Get-Process -Name 'music-listen', 'music-listen-cli' -ErrorAction SilentlyContinue
if ($busy) {
    $busy | ForEach-Object { Write-Host "进程还在跑: $($_.Name) (PID $($_.Id))" }
    throw '先关掉正在运行的 music-listen（窗口和托盘里的都要关），再打包'
}

New-Item -ItemType Directory -Force -Path dist | Out-Null

# ---- 1. pkg: 后端 ----
$backend = 'dist\music-listen-cli.exe'
Write-Host '[1/2] pkg 打包后端 →' $backend
$pkg = Find-Pkg
if ($pkg) {
    Write-Host "      pkg: $($pkg.Node)"
    & $node $pkg.Node 'music_listen_exe.js' '-t' 'node24-win-x64' '-c' 'pkg.config.json' '-o' $backend
} else {
    Write-Host '      pkg: npx --yes @yao-pkg/pkg@6.27.0（首次需要联网下载）'
    & npx --yes '@yao-pkg/pkg@6.27.0' 'music_listen_exe.js' '-t' 'node24-win-x64' '-c' 'pkg.config.json' '-o' $backend
}
if ($LASTEXITCODE -ne 0) { throw "pkg 失败，退出码 $LASTEXITCODE" }
if (-not (Test-Path $backend)) { throw 'pkg 没产出 exe' }
Write-Host ('      产出 {0:N0} 字节' -f (Get-Item $backend).Length)

# ---- 2. csc: 外壳 ----
Write-Host '[2/2] csc 编译外壳 → dist\music-listen.exe'
& $csc /nologo /target:winexe /platform:x64 /optimize+ /langversion:7.3 `
    "/r:$fx\System.dll" "/r:$fx\System.Core.dll" "/r:$fx\System.Drawing.dll" "/r:$fx\System.Windows.Forms.dll" `
    '/r:client\sdk\Microsoft.Web.WebView2.Core.dll' '/r:client\sdk\Microsoft.Web.WebView2.WinForms.dll' `
    '/win32manifest:client\app.manifest' '/win32icon:client\app.ico' `
    "/resource:$backend,backend.exe" `
    '/resource:client\sdk\WebView2Loader.dll,loader.dll' `
    '/resource:client\sdk\Microsoft.Web.WebView2.Core.dll,Wv2.Core.dll' `
    '/resource:client\sdk\Microsoft.Web.WebView2.WinForms.dll,Wv2.WinForms.dll' `
    '/out:dist\music-listen.exe' 'client\Program.cs'
if ($LASTEXITCODE -ne 0) { throw "csc 失败，退出码 $LASTEXITCODE" }
if (-not (Test-Path 'dist\music-listen.exe')) { throw 'csc 没产出 exe' }

Write-Host ''
Write-Host ('完成: dist\music-listen.exe  {0:N0} 字节' -f (Get-Item 'dist\music-listen.exe').Length)
Write-Host '        dist\music-listen-cli.exe 是同一个后端，单独拷走也能用（命令行版 + 网页版）。'
