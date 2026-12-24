param(
    [Parameter(Mandatory = $true)] [ValidateSet(1, 2, 4)] [int] $Drones,
    [string] $AirSimExe,
    [switch] $ValidateOnly
)

$ErrorActionPreference = 'Stop'
$settingsPath = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot "settings-$Drones.json")).Path
$settings = Get-Content -LiteralPath $settingsPath -Raw | ConvertFrom-Json
$vehicles = @($settings.Vehicles.PSObject.Properties.Value)
if ($vehicles.Count -ne $Drones -or $settings.LocalHostIp -ne '127.0.0.1' -or
    $settings.SimMode -ne 'Multirotor' -or $settings.ApiServerPort -lt 1024 -or $settings.ApiServerPort -gt 65535) {
    throw 'Invalid loopback AirSim multirotor profile, RPC port, or vehicle count.'
}
for ($first = 0; $first -lt $vehicles.Count; $first++) {
    $vehicle = $vehicles[$first]
    if ($vehicle.VehicleType -ne 'SimpleFlight' -or $vehicle.DefaultVehicleState -ne 'Disarmed' -or
        -not $vehicle.AutoCreate -or -not $vehicle.EnableCollisions -or $vehicle.EnableCollisionPassthrogh -or
        $vehicle.Cameras.bottom_center.Pitch -ne -90 -or $vehicle.Z -ne 0) {
        throw 'Each vehicle must start disarmed in SimpleFlight with collision checks and a downward camera.'
    }
    for ($second = $first + 1; $second -lt $vehicles.Count; $second++) {
        $deltaX = $vehicle.X - $vehicles[$second].X
        $deltaY = $vehicle.Y - $vehicles[$second].Y
        if ($deltaX * $deltaX + $deltaY * $deltaY -lt 65 * 65) {
            throw 'AirSim launch positions must have at least 65 metres of horizontal separation.'
        }
    }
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
