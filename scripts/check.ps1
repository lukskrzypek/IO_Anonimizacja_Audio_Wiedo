# Bramka jakości (PowerShell 5.1). Uruchamiać z aktywnego venv, z dowolnego katalogu.
#   .\scripts\check.ps1          # doctor (preflight), pytest bez slow, ruff, mypy, testy GUI
#   .\scripts\check.ps1 -Full    # dodatkowo pełny pytest i dym API
param(
    [switch]$Full
)

$ErrorActionPreference = "Continue"
Set-Location -LiteralPath (Join-Path $PSScriptRoot "..")

$failed = $false

function Invoke-Gate {
    param(
        [Parameter(Mandatory = $true)][string]$Title,
        [Parameter(Mandatory = $true)][scriptblock]$Action
    )
    Write-Host ""
    Write-Host "== $Title"
    & $Action
    if ($LASTEXITCODE -ne 0) {
        Write-Host "niepowodzenie: $Title (kod $LASTEXITCODE)"
        $script:failed = $true
    }
}

Invoke-Gate "doctor (preflight)" { python scripts/doctor.py }
Invoke-Gate "pytest" { python -m pytest }
Invoke-Gate "ruff check" { python -m ruff check . }
Invoke-Gate "ruff format --check" { python -m ruff format --check . }
Invoke-Gate "mypy src" { python -m mypy src }

if (Get-Command node -ErrorAction SilentlyContinue) {
    Invoke-Gate "node --test" { node --test tests/gui/logic.test.js }
} else {
    Write-Host ""
    Write-Host "pominięto"
}

if ($Full) {
    # PowerShell 5.1 nie przekazuje pustego argumentu do programu, więc -m "" idzie przez cmd.
    Invoke-Gate 'pytest -m ""' { cmd /c 'python -m pytest -m ""' }
    Invoke-Gate "smoke_api" { python scripts/smoke_api.py }
}

if ($failed) {
    exit 1
}
exit 0
