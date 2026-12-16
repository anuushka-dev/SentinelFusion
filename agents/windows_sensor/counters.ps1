[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [ValidateLength(1,128)]
    [string] $InterfaceName,
    [ValidateRange(1024,65535)]
    [int] $Port = 8000,
    [ValidateRange(1,10)]
    [int] $IntervalSeconds = 1,
    [ValidateRange(0,3600)]
    [int] $Samples = 0
)

$ErrorActionPreference = 'Stop'
$target = [System.Net.NetworkInformation.NetworkInterface]::GetAllNetworkInterfaces() |
    Where-Object { $_.Name -eq $InterfaceName } | Select-Object -First 1
if (-not $target) { throw "The configured interface is unavailable." }

$credential = $env:SENTINELFUSION_SENSOR_TOKEN
if (-not $credential) {
    $inputCredential = Read-Host 'Local sensor token' -AsSecureString
    $credential = [System.Net.NetworkCredential]::new('', $inputCredential).Password
}
if (-not $credential) { throw 'A scoped sensor token is required.' }
$headers = @{ Authorization = 'Bearer ' + $credential }
$last = $target.GetIPStatistics()
$timer = [Diagnostics.Stopwatch]::StartNew()
$reported = 0

while ($Samples -eq 0 -or $reported -lt $Samples) {
    Start-Sleep -Seconds $IntervalSeconds
    $current = $target.GetIPStatistics()
    $elapsed = $timer.Elapsed.TotalSeconds
    $timer.Restart()
    $received = $current.BytesReceived - $last.BytesReceived
    $sent = $current.BytesSent - $last.BytesSent
    $last = $current
    if ($received -lt 0 -or $sent -lt 0 -or $elapsed -gt 60) {
        Write-Warning 'Interface counter reset or gap detected. A new baseline was recorded.'
        continue
    }
    $body = @{
        event_id = [Guid]::NewGuid().ToString()
        observed_at = [DateTimeOffset]::UtcNow.ToString('o')
        sample = @{
            kind = 'interface_sample'
            interface = $InterfaceName
            interval_s = $elapsed
            bytes_received = $received
            bytes_sent = $sent
        }
    } | ConvertTo-Json -Depth 4 -Compress
    $request = @{
        Uri = "http://127.0.0.1:$Port/api/v1/ingest/windows"
        Method = 'Post'
        Headers = $headers
        ContentType = 'application/json'
        Body = $body
        TimeoutSec = 5
        MaximumRedirection = 0
        NoProxy = $true
    }
    Invoke-RestMethod @request | Out-Null
    $reported++
    Write-Output "Counter sample accepted ($reported)"
}
