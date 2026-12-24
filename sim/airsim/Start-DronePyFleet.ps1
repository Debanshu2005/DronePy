param(
    [Parameter(Mandatory = $true)] [ValidateSet(1, 2, 4)] [int] $Drones,
    [string] $Python = 'python',
    [string] $Area = 'practice field',
    [ValidateRange(0, 65535)]
    [int] $SlmPort = 0,
    [string] $FrozenModel,
    [string] $LlamaServer = 'llama-server',
    [switch] $Detect,
    [switch] $ValidateOnly
)

$ErrorActionPreference = 'Stop'
& (Join-Path $PSScriptRoot 'Start-AirSim.ps1') -Drones $Drones -ValidateOnly | Out-Null
$settingsPath = Join-Path $PSScriptRoot "settings-$Drones.json"
$settings = Get-Content -LiteralPath $settingsPath -Raw | ConvertFrom-Json
$vehicles = @($settings.Vehicles.PSObject.Properties.Name)
$places = Join-Path $PSScriptRoot 'places.json'
$site = Get-Content -LiteralPath $places -Raw | ConvertFrom-Json
if ($vehicles.Count -ne $Drones -or $settings.LocalHostIp -ne '127.0.0.1' -or -not $site.areas.PSObject.Properties[$Area]) {
    throw 'Invalid vehicle count, loopback address, or saved area.'
}
if ($FrozenModel) {
    $model = (Resolve-Path -LiteralPath $FrozenModel).Path
    $expected = '09a8fe32e692679b1091feec09e6f51190c1c482f182af92bf8760675786b73c'
    $actual = (Get-FileHash -LiteralPath $model -Algorithm SHA256).Hash
    if ($actual -ne $expected) {
        throw "The GGUF does not match the frozen Qwen V1 SHA-256. Got $actual."
    }
    Write-Output "Frozen Qwen V1 hash verified: $expected"
    if ($SlmPort -eq 0) { $SlmPort = 28080 }
}
if ($SlmPort -ne 0 -and $SlmPort -lt 1024) {
    throw 'Use a model port between 1024 and 65535.'
}
if ($SlmPort -eq $settings.ApiServerPort) {
    throw 'Choose a different port for the model server and AirSim RPC.'
}
$command = @('-m', 'dronepy.fleet', '--airsim-port', [string]$settings.ApiServerPort, '--vehicles') + $vehicles + @('--places', $places, '--area', $Area)
if ($SlmPort -gt 0) { $command += @('--slm-port', [string]$SlmPort) }
if ($Detect) { $command += '--detect' }
if ($ValidateOnly) {
    Write-Output "DronePy fleet $Drones validated with vehicles $($vehicles -join ', ')"
    return
}
Push-Location (Join-Path $PSScriptRoot '../..')
$server = $null
try {
    if ($FrozenModel) {
        if (Get-NetTCPConnection -LocalPort $SlmPort -State Listen -ErrorAction SilentlyContinue) {
            throw "Model port $SlmPort already has a listener."
        }
        $executable = (Get-Command $LlamaServer -CommandType Application).Source
        $logDir = Join-Path (Get-Location) 'logs/airsim'
        New-Item -ItemType Directory -Path $logDir -Force | Out-Null
        $server = Start-Process -FilePath $executable -ArgumentList @(
            '-m', ('"{0}"' -f $model), '--host', '127.0.0.1', '--port', $SlmPort, '-c', '2048', '--no-webui'
        ) -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $logDir 'llama-v1.stdout.log') `
            -RedirectStandardError (Join-Path $logDir 'llama-v1.stderr.log')
        $deadline = [DateTime]::UtcNow.AddSeconds(90)
        $ready = $false
        do {
            $server.Refresh()
            if ($server.HasExited) { throw "The frozen model server exited. See $logDir." }
            $listeners = Get-NetTCPConnection -OwningProcess $server.Id -LocalPort $SlmPort -State Listen `
                -ErrorAction SilentlyContinue
            if ($listeners.LocalAddress -contains '127.0.0.1') {
                try {
                    $health = Invoke-RestMethod "http://127.0.0.1:$SlmPort/health" -TimeoutSec 2
                    $ready = $health.status -eq 'ok'
                } catch {
                    $ready = $false
                }
            }
            if (-not $ready) { Start-Sleep -Milliseconds 500 }
        } until ($ready -or [DateTime]::UtcNow -ge $deadline)
        if (-not $ready) { throw "The frozen model server did not become ready. See $logDir." }
    }
    & $Python @command
    if ($LASTEXITCODE -ne 0) { throw "DronePy exited with status $LASTEXITCODE" }
} finally {
    if ($null -ne $server -and -not $server.HasExited) {
        $server.Kill()
        $server.WaitForExit()
    }
    Pop-Location
}
