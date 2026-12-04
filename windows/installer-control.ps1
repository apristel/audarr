param(
    [Parameter(Mandatory=$true)][ValidateSet('Stop','Verify')][string]$Action,
    [Parameter(Mandatory=$true)][string]$InstallDir,
    [Parameter(Mandatory=$true)][string]$DataDir,
    [Parameter(Mandatory=$true)][string]$Version
)
$ErrorActionPreference = 'Stop'
$logDir = Join-Path $DataDir 'logs'
New-Item -ItemType Directory -Path $logDir -Force | Out-Null
$logFile = Join-Path $logDir 'installer.log'
function Write-InstallLog([string]$Message) {
    Add-Content -LiteralPath $logFile -Encoding UTF8 -Value ((Get-Date -Format o) + ' ' + $Message)
}
try {
    Write-InstallLog "$Action Audarr $Version"
    if ($Action -eq 'Stop') {
        $service = Get-Service -Name Audarr -ErrorAction SilentlyContinue
        if ($service -and $service.Status -ne 'Stopped') {
            Stop-Service -Name Audarr -ErrorAction Stop
            $service.WaitForStatus('Stopped', [TimeSpan]::FromSeconds(40))
        }
        # Only this installation's Python processes. Never kill the installer itself,
        # its supervisor, or other programs merely because they share a directory.
        $python = Join-Path $InstallDir 'python\python.exe'
        $pythonw = Join-Path $InstallDir 'python\pythonw.exe'
        $running = @(Get-CimInstance Win32_Process | Where-Object {
            ($_.ExecutablePath -eq $python -or $_.ExecutablePath -eq $pythonw) -and
            $_.CommandLine -match '(?i)(?:^|\s)-m\s+audarr(?:\s|$)'
        })
        foreach ($item in $running) {
            Stop-Process -Id $item.ProcessId -Force -ErrorAction Stop
            Wait-Process -Id $item.ProcessId -Timeout 20 -ErrorAction SilentlyContinue
            if (Get-Process -Id $item.ProcessId -ErrorAction SilentlyContinue) {
                throw 'An existing Audarr process did not stop; no program files were replaced.'
            }
        }
        Write-InstallLog 'Existing Audarr stopped; ready to replace program files.'
    } else {
        $settings = Get-Content -LiteralPath (Join-Path $DataDir 'config.json') -Raw | ConvertFrom-Json
        $hostSettings = $settings.host
        $address = if ($hostSettings.bind -and $hostSettings.bind -notin @('0.0.0.0','::')) { $hostSettings.bind } else { '127.0.0.1' }
        if ($address.Contains(':') -and -not $address.StartsWith('[')) { $address = '[' + $address + ']' }
        $url = 'http://' + $address + ':' + $hostSettings.port + $hostSettings.url_base + '/api/v1/system/status'
        $deadline = (Get-Date).AddSeconds(75)
        do {
            try {
                $response = Invoke-WebRequest -UseBasicParsing -Uri $url -Headers @{'X-Api-Key'=$hostSettings.api_key} -TimeoutSec 3
                $status = $response.Content | ConvertFrom-Json
                if ($status.version -eq $Version) {
                    Write-InstallLog "Audarr $Version is responding. Installation complete."
                    exit 0
                }
            } catch { }
            Start-Sleep -Seconds 1
        } while ((Get-Date) -lt $deadline)
        throw 'The new Audarr version did not respond after startup. Check the Audarr service and logs.'
    }
    exit 0
} catch {
    Write-InstallLog ('FAILED: ' + $_.Exception.Message)
    Write-Error $_.Exception.Message -ErrorAction Continue
    exit 1
}
