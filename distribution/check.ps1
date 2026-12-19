$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot
$python = Join-Path $root 'BBC-Watch/runtime/python/python.exe'
if (!(Test-Path -LiteralPath $python)) {
    $python = Join-Path $root 'python/python.exe'
}
if (!(Test-Path -LiteralPath $python)) { throw '请先安装 BBC-Watch 运行环境或将工具放入含 python 的 MaaFgo 目录。' }
$previous = $env:FGOSHIFT_HOME
Push-Location $root
try {
    & $python -B -X utf8 -m unittest discover -s bbc_shared/tests -v
    if ($LASTEXITCODE) { throw '共享模块测试失败' }
    Set-Location BBC-Watch
    & $python -B -X utf8 -m unittest
    if ($LASTEXITCODE) { throw '命令行版测试失败' }
    foreach ($action in 'plan','check','doctor') {
        & .\rotation.cmd $action --csv .\data\example.csv
        if ($LASTEXITCODE) { throw "示例 $action 失败" }
    }
    & .\rotation.cmd rehearse --csv .\data\example.csv --batch 1 --through 2
    if ($LASTEXITCODE) { throw '示例 rehearse 失败' }
    $env:FGOSHIFT_HOME = Join-Path $PWD "debug/lite-$([guid]::NewGuid())"
    Set-Location ..\BBC-Watch-Lite
    & $python -B -X utf8 tests/test_shift.py
    if ($LASTEXITCODE) { throw 'Lite 测试失败' }
} finally {
    $env:FGOSHIFT_HOME = $previous
    Pop-Location
}
