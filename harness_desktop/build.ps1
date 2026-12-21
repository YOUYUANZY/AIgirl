[CmdletBinding()]
param([switch]$ExecutableOnly, [string]$OutputDirectory)
$ErrorActionPreference = 'Stop'
$project = Split-Path -Parent $PSScriptRoot
$buildDir = if ($env:CARGO_TARGET_DIR) { $env:CARGO_TARGET_DIR } else { Join-Path $project 'runtime/harness-native/cargo' }
$release = if ($OutputDirectory) { $OutputDirectory } else { Join-Path $project 'runtime/harness-native/desktop' }

$env:CARGO_TARGET_DIR = $buildDir
# Tauri 的开发模式会将构建目录写进二进制文件。
$features = if ($env:AIGIRL_RELEASE_BUILD) { @('--features', 'tauri/custom-protocol') } else { @() }
cargo build --locked --release @features --manifest-path (Join-Path $PSScriptRoot 'Cargo.toml')
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
$desktop = Join-Path $buildDir 'release/aigirl-harness-desktop.exe'
if ($ExecutableOnly) {
    Write-Output $desktop
    return
}
New-Item -ItemType Directory -Force -Path $release | Out-Null
Copy-Item -LiteralPath $desktop -Destination $release -Force
Copy-Item -LiteralPath (Join-Path $project 'config.toml') -Destination $release -Force
foreach ($package in @('harness', 'harness_host')) {
    $packageDir = Join-Path $release $package
    New-Item -ItemType Directory -Force -Path $packageDir | Out-Null
    foreach ($file in Get-ChildItem -LiteralPath (Join-Path $project $package) -File -Filter '*.py') {
        Copy-Item -LiteralPath $file.FullName -Destination $packageDir -Force
    }
}
foreach ($assets in @('web', 'prompts', 'tokenizers')) {
    $target = Join-Path $release "harness_host/$assets"
    New-Item -ItemType Directory -Force -Path $target | Out-Null
    foreach ($file in Get-ChildItem -LiteralPath (Join-Path $project "harness_host/$assets") -File) {
        Copy-Item -LiteralPath $file.FullName -Destination $target -Force
    }
}
Write-Output (Join-Path $release 'aigirl-harness-desktop.exe')
