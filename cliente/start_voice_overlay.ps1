param(
    [int]$ClientProcessId = 0,
    [string]$ClientRoot = (Join-Path (Split-Path -Parent $PSScriptRoot) 'client'),
    [string]$ServerIp = ''
)
$ErrorActionPreference = 'Stop'
if (-not $ClientProcessId) {
    $game = Get-CimInstance Win32_Process -Filter "Name = 'LoveRitmo.exe'" | Where-Object { $_.ExecutablePath -eq (Join-Path $ClientRoot 'LoveRitmo.exe') } | Select-Object -First 1
    if (-not $game) { return }
    $ClientProcessId = $game.ProcessId
}
$overlay = Join-Path $PSScriptRoot 'voice_overlay.py'
if (-not (Test-Path -LiteralPath $overlay)) { return }
$already = Get-CimInstance Win32_Process -Filter "Name = 'python.exe'" | Where-Object { $_.CommandLine -like ('*' + $overlay + '*') -and $_.CommandLine -match ('--pid\s+' + $ClientProcessId + '(\s|$)') }
if ($already) { return }
$logs = Join-Path (Split-Path -Parent $PSScriptRoot) 'evidence'
New-Item -ItemType Directory -Path $logs -Force | Out-Null
$python = (Get-Command python.exe -ErrorAction Stop).Source
$arguments = @(('"' + $overlay + '"'), '--pid', $ClientProcessId, '--client-root', ('"' + $ClientRoot + '"'))
if ($ServerIp) {
    $arguments += @('--server-ip', $ServerIp)
}
Start-Process -FilePath $python -ArgumentList $arguments -WorkingDirectory (Split-Path -Parent $PSScriptRoot) -WindowStyle Hidden -RedirectStandardOutput (Join-Path $logs "voice-$ClientProcessId-stdout.log") -RedirectStandardError (Join-Path $logs "voice-$ClientProcessId-stderr.log") | Out-Null
