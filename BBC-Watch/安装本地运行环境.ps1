param([string]$Maa='E:\code\MaaFgo',[string]$BBC='E:\game\BBchannel',[string]$Csv="$env:USERPROFILE\Downloads\羁绊轮换.csv")
$ErrorActionPreference='Stop'
Set-Location -LiteralPath $PSScriptRoot
if(Test-Path runtime){throw 'runtime 已存在，不覆盖。'}
foreach($item in @("$Maa\python\python.exe","$Maa\python\python312._pth","$BBC\dist\BBchannel64\BBchannel.exe",$Csv)){
 if(!(Test-Path -LiteralPath $item)){throw "缺少 $item"}
}
robocopy "$Maa\python" runtime\python /E /XJ /R:1 /W:1 /XD __pycache__ /NFL /NDL /NJH /NP
if($LASTEXITCODE -ge 8){throw 'Python copy failed'}
Set-Content runtime\python\python312._pth -Value ((Get-Content "$Maa\python\python312._pth" -Raw).TrimEnd()+[Environment]::NewLine+'..\..') -Encoding ascii
robocopy $BBC runtime\BBchannel /E /XJ /R:1 /W:1 /XD tmp stuck_imgs "$BBC\apks" __pycache__ /XF *.log *Error*.png gamewnd.png /NFL /NDL /NJH /NP
if($LASTEXITCODE -ge 8){throw 'BBC copy failed'}
Copy-Item -LiteralPath $Csv -Destination 'data\羁绊轮换.csv'
& .\rotation.cmd check
exit $LASTEXITCODE
