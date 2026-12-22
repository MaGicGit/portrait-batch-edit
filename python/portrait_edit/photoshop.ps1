param(
    [Parameter(Mandatory)][string]$SourceUri,
    [Parameter(Mandatory)][string]$FolderUri,
    [Parameter(Mandatory)][int]$Width,
    [Parameter(Mandatory)][int]$Height,
    [Parameter(Mandatory)][string]$Patches,
    [Parameter(Mandatory)][string]$Regions,
    [Parameter(Mandatory)][string]$Details
)

$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
try {
    $app = New-Object -ComObject Photoshop.Application
    $scriptPath = Join-Path $PSScriptRoot 'retouch.jsx'
    $values = [object[]]@($SourceUri, $FolderUri, "$Width", "$Height", $Patches, $Regions, $Details)
    $response = $app.DoJavaScriptFile($scriptPath, $values, 1)
    if ($response -ne 'retouched') { throw "Unexpected Photoshop response: $response" }
    [Console]::WriteLine('retouched')
} catch {
    [Console]::Error.WriteLine($_.Exception.Message)
    exit 1
}
