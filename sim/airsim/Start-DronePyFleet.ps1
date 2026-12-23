param(
    [Parameter(Mandatory = $true)] [ValidateSet(1, 2, 4)] [int] $Drones,
    [string] $Python = 'python',
    [string] $Area = 'practice field',
    [int] $SlmPort = 0,
    [switch] $Detect,
    [switch] $ValidateOnly
)

$ErrorActionPreference = 'Stop'
$settingsPath = Join-Path $PSScriptRoot "settings-$Drones.json"
$settings = Get-Content -LiteralPath $settingsPath -Raw | ConvertFrom-Json
$vehicles = @($settings.Vehicles.PSObject.Properties.Name)
$places = Join-Path $PSScriptRoot 'places.json'
$site = Get-Content -LiteralPath $places -Raw | ConvertFrom-Json
if ($vehicles.Count -ne $Drones -or $settings.LocalHostIp -ne '127.0.0.1' -or -not $site.areas.PSObject.Properties[$Area]) {
    throw 'Invalid vehicle count, loopback address, or saved area.'
}
$command = @('-m', 'dronepy.fleet', '--airsim-port', [string]$settings.ApiServerPort, '--vehicles') + $vehicles + @('--places', $places, '--area', $Area)
if ($SlmPort -gt 0) { $command += @('--slm-port', [string]$SlmPort) }
if ($Detect) { $command += '--detect' }
if ($ValidateOnly) {
    Write-Output "DronePy fleet $Drones validated with vehicles $($vehicles -join ', ')"
    return
}
Push-Location (Join-Path $PSScriptRoot '../..')
try {
    & $Python @command
    if ($LASTEXITCODE -ne 0) { throw "DronePy exited with status $LASTEXITCODE" }
} finally {
    Pop-Location
}
