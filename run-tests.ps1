$ErrorActionPreference = "Stop"
$pythonBin = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
Push-Location (Join-Path $PSScriptRoot "python")
try {
    if (Test-Path -LiteralPath $pythonBin) {
        & $pythonBin -m unittest discover -s tests -v
    } else {
        py -3 -m unittest discover -s tests -v
    }
    $result = $LASTEXITCODE
} finally {
    Pop-Location
}
if ($result -eq 0) {
    if (Get-Command node -ErrorAction SilentlyContinue) {
        & node --test (Join-Path $PSScriptRoot "scripts\adobe-connector.test.js")
        $result = $LASTEXITCODE
    } else {
        Write-Warning "Node.js 18+ is needed for the Adobe connector tests. Skipping them."
    }
}
exit $result
