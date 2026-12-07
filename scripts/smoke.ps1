$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$composeArguments = @('compose', '--project-directory', $projectRoot, '-f', (Join-Path $projectRoot 'compose.yaml'))

function Invoke-Compose {
    param([string[]] $Arguments)
    & docker @composeArguments @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "docker compose failed: $($Arguments -join ' ')"
    }
}

function Assert-Response {
    param([string] $Url, [int] $ExpectedStatus, [string] $BankCode = '')
    $output = @(Invoke-Compose -Arguments @('exec', '-T', 'bank-integration', 'curl',
        '--silent', '--show-error', '--max-time', '10', '--write-out', '\n%{http_code}', $Url))
    $status = [int]$output[-1]
    $body = ($output[0..($output.Count - 2)] -join "`n") | ConvertFrom-Json
    if ($status -ne $ExpectedStatus) {
        throw "$Url expected $ExpectedStatus, got $status"
    }
    if ($BankCode -and ($body.bankCode -ne $BankCode -or $body.status -ne 'available')) {
        throw "$Url returned an unexpected bank contract"
    }
    if ($ExpectedStatus -eq 503 -and $body.error -ne 'Dependency unavailable.') {
        throw "$Url exposed an unexpected error response"
    }
    Write-Host "PASS $Url -> $status"
}

$configuration = (Invoke-Compose -Arguments @('config', '--format', 'json') | Out-String) | ConvertFrom-Json
$applicationServices = @($configuration.services.PSObject.Properties.Name | Where-Object {
    $_ -notin @('redis', 'kafka', 'postgres', 'elasticsearch', 'kibana', 'filebeat', 'observability-setup')
})
Invoke-Compose -Arguments (@('up', '-d', '--no-build', '--wait', '--wait-timeout', '180') + $applicationServices)

foreach ($url in @('http://127.0.0.1:5000/healthz', 'http://127.0.0.1:5001/healthz', 'http://127.0.0.1:5001/')) {
    $response = Invoke-WebRequest -UseBasicParsing -Uri $url -TimeoutSec 10
    if ($response.StatusCode -ne 200) {
        throw "Host endpoint failed: $url"
    }
    if ($url -eq 'http://127.0.0.1:5001/' -and $response.Content -notmatch 'AdminWeb') {
        throw 'AdminWeb page was not rendered'
    }
    Write-Host "PASS host $url"
}

$containerIds = @(Invoke-Compose -Arguments @('ps', '-q'))
$containers = (& docker inspect @containerIds) | ConvertFrom-Json
if ($LASTEXITCODE -ne 0) {
    throw 'Cannot inspect container port bindings'
}
$applications = @($containers | Where-Object { $_.Config.Labels.'com.docker.compose.service' -notin @('redis', 'kafka', 'postgres', 'elasticsearch', 'kibana', 'filebeat', 'observability-setup') })
if ($applications.Count -ne 13) {
    throw 'Expected all 13 application services'
}
foreach ($container in $containers) {
    $service = $container.Config.Labels.'com.docker.compose.service'
    if ($service -eq 'jobs-and-reporting' -and -not $container.State.Running) {
        throw 'Worker is not running'
    }
    foreach ($port in $container.NetworkSettings.Ports.PSObject.Properties) {
        foreach ($binding in $port.Value) {
            if ($service -notin @('public-api', 'admin-web', 'kibana') -or $binding.HostIp -ne '127.0.0.1') {
                throw "Unexpected published port on $service"
            }
        }
    }
}
Write-Host 'PASS worker process and host port isolation'

$baseUrl = 'http://bank-integration:8080'
Assert-Response "$baseUrl/internal/banks/bank-a/status" 200 'bank-a'
Assert-Response "$baseUrl/internal/banks/bank-b/status" 200 'bank-b'
Assert-Response "$baseUrl/internal/banks/unknown/status" 404

try {
    Invoke-Compose -Arguments @('stop', 'bank-a-simulator')
    Assert-Response "$baseUrl/internal/banks/bank-a/status" 503
    Assert-Response "$baseUrl/internal/banks/bank-b/status" 200 'bank-b'
    Assert-Response "$baseUrl/healthz" 200
    Assert-Response 'http://bank-a-acl:8080/healthz' 200
}
finally {
    Invoke-Compose -Arguments @('up', '-d', '--no-build', '--wait', '--wait-timeout', '60', 'bank-a-simulator')
}
Assert-Response "$baseUrl/internal/banks/bank-a/status" 200 'bank-a'
Write-Host 'All Compose smoke checks passed.'
