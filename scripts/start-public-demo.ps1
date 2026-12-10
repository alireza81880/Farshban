<#
.SYNOPSIS
    Starts the local Farshban demo application (if not already running) and exposes it
    via a temporary Cloudflare Quick Tunnel HTTPS URL.
#>

[CmdletBinding()]
param(
    [string]$BindHost = "127.0.0.1",
    [int]$Port = 8000
)

$ErrorActionPreference = "Stop"

$ProjectRoot = Split-Path -Parent $PSScriptRoot
$VenvPython = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
$CloudflaredExe = Join-Path $ProjectRoot ".tools\cloudflared\cloudflared.exe"
$LocalUrl = "http://${BindHost}:${Port}"

function Test-LocalHealth {
    param([string]$BaseUrl)
    try {
        $rootResp = Invoke-WebRequest -Uri "$BaseUrl/" -UseBasicParsing -TimeoutSec 3
        if ($rootResp.StatusCode -ne 200) {
            return $false
        }
        $syncResp = Invoke-WebRequest -Uri "$BaseUrl/partials/sync" -UseBasicParsing -TimeoutSec 3
        return ($syncResp.StatusCode -eq 200)
    } catch {
        return $false
    }
}

Write-Host "=== Farshban Public Demo Launcher ===" -ForegroundColor Cyan
Write-Host "Project root: $ProjectRoot"

if (-not (Test-Path $VenvPython)) {
    Write-Error "Virtual environment Python not found at '$VenvPython'. Create .venv and install dependencies first."
    exit 1
}

if (-not (Test-Path $CloudflaredExe)) {
    Write-Error "cloudflared.exe not found at '$CloudflaredExe'. Download it to .tools\cloudflared\cloudflared.exe first."
    exit 1
}

# 1. Start Farshban in a separate visible PowerShell window if not already healthy
if (Test-LocalHealth -BaseUrl $LocalUrl) {
    Write-Host "[OK] Farshban is already running and healthy at $LocalUrl" -ForegroundColor Green
} else {
    Write-Host "[*] Starting Farshban in a separate PowerShell window ($LocalUrl)..." -ForegroundColor Yellow
    $appCommand = "Set-Location '$ProjectRoot'; `$env:DEMO_MODE='true'; `$env:LIVE_ENABLED='false'; `$env:HOST='$BindHost'; `$env:PORT='$Port'; & '$VenvPython' -m farshban"
    try {
        Start-Process -FilePath "powershell.exe" -ArgumentList @("-NoExit", "-ExecutionPolicy", "Bypass", "-Command", $appCommand) -WorkingDirectory $ProjectRoot | Out-Null
    } catch {
        Write-Error "Failed to launch Farshban PowerShell window: $_"
        exit 1
    }

    Write-Host "[*] Waiting for Farshban health check at $LocalUrl ..." -ForegroundColor Yellow
    $ready = $false
    for ($i = 1; $i -le 30; $i++) {
        Start-Sleep -Seconds 1
        if (Test-LocalHealth -BaseUrl $LocalUrl) {
            $ready = $true
            break
        }
    }

    if (-not $ready) {
        Write-Error "Farshban did not pass health check at $LocalUrl within 30 seconds. Check the Farshban PowerShell window for startup errors."
        exit 1
    }
    Write-Host "[OK] Farshban passed health check at $LocalUrl" -ForegroundColor Green
}

# 2. Start Cloudflare Quick Tunnel and print the generated HTTPS URL clearly
Write-Host "[*] Starting Cloudflare Quick Tunnel -> $LocalUrl ..." -ForegroundColor Yellow
Write-Host "[*] Note: Closing this tunnel will NOT stop the Farshban application window." -ForegroundColor DarkGray

$urlPrinted = $false
$tunnelPattern = 'https://[a-zA-Z0-9-]+\.trycloudflare\.com'

# cloudflared writes logs to stderr; temporarily set Continue so PowerShell does not treat stderr as a terminating error
$prevErrorAction = $ErrorActionPreference
$ErrorActionPreference = "Continue"
& $CloudflaredExe tunnel --url $LocalUrl 2>&1 | ForEach-Object {
    $line = if ($_ -is [System.Management.Automation.ErrorRecord]) { $_.Exception.Message } else { $_.ToString() }
    Write-Host $line
    if (-not $urlPrinted -and $line -match $tunnelPattern) {
        $publicUrl = $Matches[0]
        $urlPrinted = $true
        Write-Host ""
        Write-Host "========================================================" -ForegroundColor Green
        Write-Host "  PUBLIC DEMO URL: $publicUrl" -ForegroundColor Green
        Write-Host "  LOCAL URL:       $LocalUrl" -ForegroundColor Cyan
        Write-Host "  Press Ctrl+C to stop the tunnel (app stays running)." -ForegroundColor DarkGray
        Write-Host "========================================================" -ForegroundColor Green
        Write-Host ""
    }
}
$ErrorActionPreference = $prevErrorAction

$exitCode = $LASTEXITCODE
if ($exitCode -ne 0 -and $null -ne $exitCode) {
    Write-Warning "cloudflared exited with code $exitCode. Farshban remains running at $LocalUrl."
}
