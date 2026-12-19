$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot
$commit = git -C $root rev-parse --verify HEAD
if ($LASTEXITCODE) { throw '无法读取 HEAD' }
$dir = New-Item -ItemType Directory -Force -Path (Join-Path $root 'BBC-Watch/debug')
$zip = Join-Path $dir.FullName "BBC-Watch-$($commit.Substring(0,12)).zip"
if (Test-Path -LiteralPath $zip) { throw "文件已存在，请先核对 $zip" }
git -C $root archive --format=zip "--output=$zip" $commit -- bbc_shared BBC-Watch BBC-Watch-Lite distribution README.md AGENTS.md LICENSE 轮换环境自检.cmd
if ($LASTEXITCODE) { throw '导出失败' }
Get-FileHash -LiteralPath $zip | Format-List Path,Hash
