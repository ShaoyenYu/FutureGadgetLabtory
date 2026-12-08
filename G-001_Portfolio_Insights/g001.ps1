# G-001 background service manager: .\g001.ps1 start | stop | restart | status
param(
    [ValidateSet('start', 'stop', 'restart', 'status')]
    [string]$Action = 'status'
)

$runDir = Join-Path $PSScriptRoot '.run'
$services = @(
    @{ Name = 'backend'; Dir = 'backend'; Port = 8000; Url = 'http://localhost:8000/docs'
       Command = 'python -m uvicorn main:app --reload --host 0.0.0.0 --port 8000 --log-level info --log-config logging.json' },
    @{ Name = 'frontend'; Dir = 'frontend-vue'; Port = 5173; Url = 'http://localhost:5173/'
       Command = 'npm run dev -- --strictPort' }
)

function Test-Port($port) {
    [bool](Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue)
}

# The pid file keeps "pid,startTicks" so that a reused pid is never killed
function Get-ServiceProcess($name) {
    $pidFile = Join-Path $runDir "$name.pid"
    if (-not (Test-Path $pidFile)) { return $null }
    $id, $ticks = (Get-Content $pidFile) -split ','
    $process = Get-Process -Id $id -ErrorAction SilentlyContinue
    if ($process -and "$($process.StartTime.Ticks)" -eq $ticks) { return $process }
    return $null
}

function Start-G001 {
    New-Item -ItemType Directory -Force $runDir | Out-Null
    Set-Content (Join-Path $runDir '.gitignore') '*'
    foreach ($service in $services) {
        $name = $service.Name
        if (Get-ServiceProcess $name) { Write-Host "$name already running"; continue }
        if (Test-Port $service.Port) { Write-Host "$name NOT started: port $($service.Port) is used by another process"; continue }

        $log = Join-Path $runDir "$name.log"
        $process = Start-Process cmd.exe -PassThru -WindowStyle Hidden `
            -WorkingDirectory (Join-Path $PSScriptRoot $service.Dir) `
            -ArgumentList "/c $($service.Command) > `"$log`" 2>&1"
        Set-Content (Join-Path $runDir "$name.pid") "$($process.Id),$($process.StartTime.Ticks)"

        for ($i = 0; $i -lt 60 -and -not (Test-Port $service.Port) -and -not $process.HasExited; $i++) {
            Start-Sleep -Milliseconds 500
        }
        if (Test-Port $service.Port) { Write-Host "$name started: $($service.Url)" }
        else { Write-Host "$name failed to start, see $log" }
    }
}

function Stop-G001 {
    foreach ($service in $services) {
        $name = $service.Name
        $process = Get-ServiceProcess $name
        if ($process) {
            taskkill /PID $process.Id /T /F | Out-Null
            Write-Host "$name stopped"
        } else {
            Write-Host "$name not running"
        }
        Remove-Item (Join-Path $runDir "$name.pid") -ErrorAction SilentlyContinue
    }
}

function Show-G001 {
    foreach ($service in $services) {
        if (Get-ServiceProcess $service.Name) { Write-Host "$($service.Name): running  $($service.Url)" }
        else { Write-Host "$($service.Name): stopped" }
    }
}

switch ($Action) {
    'start'   { Start-G001 }
    'stop'    { Stop-G001 }
    'restart' { Stop-G001; Start-G001 }
    'status'  { Show-G001 }
}
