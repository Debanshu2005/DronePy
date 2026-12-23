param(
    [Parameter(Mandatory = $true)] [ValidateSet(1, 2, 4)] [int] $Drones,
    [string] $AirSimExe,
    [switch] $ValidateOnly
)

$ErrorActionPreference = 'Stop'
$settingsPath = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot "settings-$Drones.json")).Path
$settings = Get-Content -LiteralPath $settingsPath -Raw | ConvertFrom-Json
$vehicles = @($settings.Vehicles.PSObject.Properties.Name)
if ($vehicles.Count -ne $Drones -or $settings.LocalHostIp -ne '127.0.0.1') {
    throw 'Invalid loopback AirSim profile or vehicle count.'
}
if ($ValidateOnly) {
    Write-Output "AirSim profile $Drones validated at $settingsPath"
    return
}
if (-not $AirSimExe -or -not (Test-Path -LiteralPath $AirSimExe -PathType Leaf)) {
    throw 'Provide the path to your AirSim environment executable with -AirSimExe.'
}
$simulator = (Resolve-Path -LiteralPath $AirSimExe).Path
& $simulator "-settings=$settingsPath"
