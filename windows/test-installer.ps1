# Runs only on a disposable Windows CI runner. Exercises the real LocalSystem
# service stopping its own process tree while its independent installer survives.
param([Parameter(Mandatory=$true)][string]$Installer)
$ErrorActionPreference='Stop'
$Installer=(Resolve-Path -LiteralPath $Installer).Path
$installDir=Join-Path $env:ProgramFiles 'Audarr'
$dataDir=Join-Path $env:ProgramData 'Audarr'
$p=Start-Process -FilePath $Installer -ArgumentList '/S /MODE=service' -Wait -PassThru -WindowStyle Hidden
if($p.ExitCode -ne 0){throw "Fresh installer failed: $($p.ExitCode)"}
$settings=Get-Content (Join-Path $dataDir 'config.json') -Raw | ConvertFrom-Json
$headers=@{'X-Api-Key'=$settings.host.api_key}
$base='http://127.0.0.1:8690/api/v1'
$version=(Invoke-RestMethod "$base/system/status" -Headers $headers).version
$before=Get-FileHash (Join-Path $dataDir 'config.json')
$sentinel=Join-Path $dataDir 'existing-music-sentinel.flac'
[IO.File]::WriteAllBytes($sentinel,[byte[]](1,2,3,4,5))
$sentinelHash=(Get-FileHash $sentinel).Hash
Stop-Service Audarr
(Get-Service Audarr).WaitForStatus('Stopped',[TimeSpan]::FromSeconds(40))
# Only release downloads are replaced with the locally built artifact. The
# application, authenticated install API, service, WMI handoff and NSIS are real.
$fixture=@'
from pathlib import Path
import hashlib,json,time
from audarr import config,updates
config.load()
version=config.VERSION
installer=Path(INSTALLER)
body=installer.read_bytes()
name='AudarrSetup-'+version+'.exe'
url='https://github.com/apristel/audarr/releases/download/v'+version+'/'+name
sums_url='https://github.com/apristel/audarr/releases/download/v'+version+'/SHA256SUMS.txt'
original=updates.http
def download(address,**kwargs):
    if address==url:return body,'application/octet-stream'
    if address==sums_url:return (hashlib.sha256(body).hexdigest()+'  '+name+'\n').encode(),'text/plain'
    return original(address,**kwargs)
updates.http=download
updates._save({'checked':time.time(),'checked_for':'0.0.1','latest':{'version':version,'assets':{name:url,'SHA256SUMS.txt':sums_url}}})
config.VERSION='0.0.1'
from audarr.__main__ import main
main()
'@
$literal=ConvertTo-Json $Installer -Compress
$fixture=$fixture.Replace('INSTALLER',$literal)
[IO.File]::WriteAllText((Join-Path $installDir 'app\update_fixture.py'),$fixture,[Text.UTF8Encoding]::new($false))
$xml=Join-Path $installDir 'AudarrService.xml'
$content=(Get-Content $xml -Raw).Replace('<arguments>-m audarr</arguments>','<arguments>-m update_fixture</arguments>')
[IO.File]::WriteAllText($xml,$content,[Text.UTF8Encoding]::new($false))
Start-Service Audarr
$deadline=(Get-Date).AddSeconds(45)
do {
    try {$state=Invoke-RestMethod "$base/system/update" -Headers $headers;if($state.current -eq '0.0.1'){break}}catch{}
    Start-Sleep -Seconds 1
}while((Get-Date) -lt $deadline)
if($state.current -ne '0.0.1'){throw 'The service upgrade fixture did not start'}
Invoke-RestMethod "$base/system/update/install" -Method Post -ContentType 'application/json' -Body '{}' -Headers $headers | Out-Null
$deadline=(Get-Date).AddSeconds(150)
do {
    try {
        $state=Invoke-RestMethod "$base/system/update" -Headers $headers -TimeoutSec 3
        if($state.current -eq $version -and $state.install.state -eq 'complete'){break}
        if($state.install.state -eq 'error'){throw $state.install.message}
    }catch {if($_.Exception.Message -match 'installer|install failed'){throw}}
    Start-Sleep -Seconds 2
}while((Get-Date) -lt $deadline)
if($state.current -ne $version -or $state.install.state -ne 'complete'){throw 'The real service update did not complete'}
if((Get-FileHash (Join-Path $dataDir 'config.json')).Hash -ne $before.Hash){throw 'Settings changed during upgrade'}
if((Get-FileHash $sentinel).Hash -ne $sentinelHash){throw 'Existing music changed during upgrade'}
foreach($shortcut in @((Join-Path $env:PUBLIC 'Desktop\Audarr.lnk'),(Join-Path $env:ProgramData 'Microsoft\Windows\Start Menu\Programs\Audarr\Open Audarr.lnk'))){
    if(-not(Test-Path -LiteralPath $shortcut)){throw "Missing shortcut: $shortcut"}
}
& (Join-Path $installDir 'python\python.exe') -c "import io,qrcode; b=io.BytesIO(); qrcode.make('Audarr installer QR smoke test').save(b,format='PNG'); assert b.getvalue().startswith(bytes.fromhex('89504e470d0a1a0a'))"
if($LASTEXITCODE -ne 0){throw 'Installed authenticator QR generation failed'}
& (Join-Path $installDir 'python\python.exe') windows/test-recognition-runtime.py (Join-Path $installDir 'tools\songrec')
if($LASTEXITCODE -ne 0){throw 'Installed Windows recognition runtime failed'}
$recognition = Invoke-RestMethod "$base/music/identify" -Headers $headers
if(-not $recognition.available){throw 'Installed Windows service cannot find the bundled recognition tools'}
Get-Content (Join-Path $dataDir 'logs\installer.log')
Write-Output "Verified real Windows service update to $version; settings, music and shortcuts preserved."
