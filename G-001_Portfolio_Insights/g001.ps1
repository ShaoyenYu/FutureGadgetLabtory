# G-001 service manager: .\g001.ps1 [toggle|start|stop|restart|status] [-Foreground|-fg] [-Install]
# Also supports dot-sourcing: . .\g001.ps1 [args]
param(
    [ValidateSet('toggle', 'start', 'stop', 'restart', 'status')]
    [string]$Action = 'toggle',
    [Alias('fg')]
    [switch]$Foreground,
    [switch]$Install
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
    $raw = Get-Content $pidFile -Raw -ErrorAction SilentlyContinue
    if ([string]::IsNullOrWhiteSpace($raw)) { return $null }
    $parts = $raw.Trim() -split ','
    if ($parts.Count -lt 2) { return $null }
    $id = 0
    if (-not [int]::TryParse($parts[0], [ref]$id)) { return $null }
    $ticks = $parts[1]
    $process = Get-Process -Id $id -ErrorAction SilentlyContinue
    if ($process -and "$($process.StartTime.Ticks)" -eq $ticks) { return $process }
    return $null
}

function Ensure-Dependencies {
    $needBackendInstall = $Install.IsPresent
    if (-not $needBackendInstall) {
        python -c "import fastapi, uvicorn, pydantic, httpx" 2>$null
        if ($LASTEXITCODE -ne 0) { $needBackendInstall = $true }
    }
    if ($needBackendInstall) {
        Write-Host "Installing backend dependencies..."
        python -m pip install -r (Join-Path $PSScriptRoot 'backend\requirements.txt')
        if ($LASTEXITCODE -ne 0) {
            Write-Host "Failed to install backend dependencies."
            return $false
        }
    }

    $viteBin = Join-Path $PSScriptRoot 'frontend-vue\node_modules\.bin\vite.cmd'
    if ($Install.IsPresent -or -not (Test-Path $viteBin)) {
        Write-Host "Installing frontend dependencies..."
        Push-Location (Join-Path $PSScriptRoot 'frontend-vue')
        try {
            npm install
            if ($LASTEXITCODE -ne 0) {
                Write-Host "Failed to install frontend dependencies."
                return $false
            }
        } finally {
            Pop-Location
        }
    }

    return $true
}

function Start-G001 {
    if (-not (Ensure-Dependencies)) { return }

    New-Item -ItemType Directory -Force $runDir | Out-Null
    Set-Content (Join-Path $runDir '.gitignore') '*'
    foreach ($service in $services) {
        $name = $service.Name
        if (Get-ServiceProcess $name) { Write-Host "$name already running"; continue }
        if (Test-Port $service.Port) { Write-Host "$name NOT started: port $($service.Port) is used by another process"; continue }

        $log = Join-Path $runDir "$name.log"
        $workDir = Join-Path $PSScriptRoot $service.Dir
        if ($Foreground) {
            $process = Start-Process cmd.exe -PassThru `
                -WorkingDirectory $workDir `
                -ArgumentList "/k title G-001 $name && $($service.Command)"
        } else {
            $process = Start-Process cmd.exe -PassThru -WindowStyle Hidden `
                -WorkingDirectory $workDir `
                -ArgumentList "/c $($service.Command) > `"$log`" 2>&1"
        }
        Set-Content (Join-Path $runDir "$name.pid") "$($process.Id),$($process.StartTime.Ticks)"

        for ($i = 0; $i -lt 60 -and -not (Test-Port $service.Port) -and -not $process.HasExited; $i++) {
            Start-Sleep -Milliseconds 500
        }
        if (Test-Port $service.Port) {
            if ($Foreground) {
                Write-Host "$name started (foreground): $($service.Url)"
            } else {
                Write-Host "$name started (background): $($service.Url)  (log: $log)"
            }
        } else {
            Write-Host "$name failed to start, see $log"
        }
    }
}

function Stop-G001 {
    foreach ($service in $services) {
        $name = $service.Name
        $process = Get-ServiceProcess $name
        if ($process) {
            taskkill /PID $process.Id /T /F 2>$null | Out-Null
            Write-Host "$name stopped"
        } else {
            Write-Host "$name not running"
        }
        Remove-Item (Join-Path $runDir "$name.pid") -ErrorAction SilentlyContinue
    }
}

function Show-G001 {
    foreach ($service in $services) {
        $proc = Get-ServiceProcess $service.Name
        if ($proc) {
            Write-Host "$($service.Name): running (PID $($proc.Id))  $($service.Url)"
        } elseif (Test-Port $service.Port) {
            Write-Host "$($service.Name): stopped (port $($service.Port) in use by another process)"
        } else {
            Write-Host "$($service.Name): stopped"
        }
    }
}

function Toggle-G001 {
    $anyRunning = $false
    foreach ($service in $services) {
        if (Get-ServiceProcess $service.Name) {
            $anyRunning = $true
            break
        }
    }
    if ($anyRunning) {
        Write-Host "G-001 is running -> stopping..."
        Stop-G001
    } else {
        Write-Host "G-001 is stopped -> starting..."
        Start-G001
    }
}

switch ($Action) {
    'toggle'  { Toggle-G001 }
    'start'   { Start-G001 }
    'stop'    { Stop-G001 }
    'restart' { Stop-G001; Start-G001 }
    'status'  { Show-G001 }
}
