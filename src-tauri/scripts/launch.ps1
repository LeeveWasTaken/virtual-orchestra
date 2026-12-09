# Starts the desktop app from its release build: the desktop shortcut runs this.
#
#   powershell -NoProfile -File src-tauri\scripts\launch.ps1 [-Rebuild] [-- <the app's arguments, e.g. --piece beethoven-5>]
#   powershell -NoProfile -File src-tauri\scripts\launch.ps1 -Install    # puts the "Virtual Orchestra" shortcut on the desktop
#
# - When the app or the shell has changed since the build (any file of app/ or src-tauri/ that goes into it is newer
#   than target/release/virtual-orchestra.exe), it runs `pnpm --dir src-tauri build` first, in a console window of
#   its own that shows the build and stays open when the build fails. The engine (music/) and the pieces' data
#   (app/public/data) are read from the checkout as they are: a change there needs no build.
# - When the release app is already running, its window comes to the front instead: a second app would start a
#   second engine, and the build could not replace the running binary.
param(
    [switch]$Install,
    [switch]$Rebuild,
    [Parameter(ValueFromRemainingArguments = $true)][string[]]$AppArgs
)
$ErrorActionPreference = "Stop"
$shellDir = Split-Path -Parent $PSScriptRoot
$root = Split-Path -Parent $shellDir
$exe = Join-Path $shellDir "target\release\virtual-orchestra.exe"

if ($Install) {
    $desktop = [Environment]::GetFolderPath("Desktop")
    $lnk = Join-Path $desktop "Virtual Orchestra.lnk"
    $ws = New-Object -ComObject WScript.Shell
    $s = $ws.CreateShortcut($lnk)
    $s.TargetPath = Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe"
    $s.Arguments = "-NoProfile -NonInteractive -WindowStyle Hidden -File `"$PSCommandPath`""
    $s.WorkingDirectory = $root
    $s.IconLocation = (Join-Path $shellDir "icons\icon.ico") + ",0"
    $s.WindowStyle = 7  # minimised: the launcher's own console does not flash up
    $s.Description = "Virtual Orchestra: a library of pieces, played by a virtual orchestra"
    $s.Save()
    Write-Output "wrote $lnk"
    exit 0
}

$running = Get-Process -Name "virtual-orchestra" -ErrorAction SilentlyContinue |
    Where-Object { $_.Path -and ($_.Path -ieq $exe) } | Select-Object -First 1
if ($running) {
    $ws = New-Object -ComObject WScript.Shell
    [void]$ws.AppActivate($running.Id)
    exit 0
}

function Get-NewestSource {
    $app = Join-Path $root "app"
    $paths = @(
        (Join-Path $app "src"), (Join-Path $app "index.html"), (Join-Path $app "package.json"),
        (Join-Path $app "pnpm-lock.yaml"), (Join-Path $shellDir "src"), (Join-Path $shellDir "capabilities"),
        (Join-Path $shellDir "icons"), (Join-Path $shellDir "Cargo.toml"), (Join-Path $shellDir "Cargo.lock"),
        (Join-Path $shellDir "build.rs"), (Join-Path $shellDir "tauri.conf.json"),
        (Join-Path $shellDir "scripts\build.mjs")
    )
    $files = @()
    foreach ($p in $paths) { if (Test-Path $p) { $files += Get-ChildItem -LiteralPath $p -File -Recurse } }
    $files += Get-ChildItem -LiteralPath $app -File | Where-Object { $_.Name -match '^(vite\.config\..*|tsconfig.*\.json)$' }
    $public = Join-Path $app "public"
    if (Test-Path $public) {
        $files += Get-ChildItem -LiteralPath $public -File
        $files += Get-ChildItem -LiteralPath $public -Directory | Where-Object { $_.Name -ne "data" } |
            ForEach-Object { Get-ChildItem -LiteralPath $_.FullName -File -Recurse }
    }
    ($files | Measure-Object -Property LastWriteTimeUtc -Maximum).Maximum
}

# When the build last ran: cargo leaves the binary as it is when a change did not reach it (a test file, say), so the
# launcher keeps its own stamp, dated at the start of its last good build.
$stamp = Join-Path $shellDir "target\release\launch.stamp"

function Test-Stale {
    if (-not (Test-Path $exe)) { return $true }
    $built = (Get-Item -LiteralPath $exe).LastWriteTimeUtc
    if (Test-Path $stamp) {
        $t = (Get-Item -LiteralPath $stamp).LastWriteTimeUtc
        if ($t -gt $built) { $built = $t }
    }
    return (Get-NewestSource) -gt $built
}

if ($Rebuild -or (Test-Stale)) {
    $started = (Get-Date).ToUniversalTime()
    $cmd = "title Virtual Orchestra: building the app & echo The app or the shell has changed since the last build: building it (pnpm --dir src-tauri build). & echo. & " +
        "call pnpm --dir src-tauri build || (echo. & echo The build failed: the app does not start. & pause & exit 1)"
    $build = Start-Process -FilePath (Join-Path $env:SystemRoot "System32\cmd.exe") -ArgumentList "/c", $cmd `
        -WorkingDirectory $root -Wait -PassThru
    if ($build.ExitCode -ne 0 -or -not (Test-Path $exe)) { exit 1 }
    Set-Content -LiteralPath $stamp -Value $started.ToString("o")
    (Get-Item -LiteralPath $stamp).LastWriteTimeUtc = $started
}

if ($AppArgs) {
    Start-Process -FilePath $exe -ArgumentList $AppArgs -WorkingDirectory $root
} else {
    Start-Process -FilePath $exe -WorkingDirectory $root
}
