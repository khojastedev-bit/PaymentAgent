$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot

foreach ($case in @(
    @{ Folder = 'services/PublicApi'; Service = 'public-api'; Project = 'paymentagent-check-api' },
    @{ Folder = 'services/banks/BankA.Acl'; Service = 'bank-a-acl'; Project = 'paymentagent-check-acl' }
)) {
    Push-Location (Join-Path $projectRoot $case.Folder)
    try {
        & docker compose -p $case.Project config --quiet
        if ($LASTEXITCODE -ne 0) { throw 'Standalone configuration failed' }
        & docker compose -p $case.Project up --build -d --wait --wait-timeout 180
        if ($LASTEXITCODE -ne 0) { throw 'Standalone startup failed' }
        & docker compose -p $case.Project exec -T $case.Service curl --fail --silent --show-error http://127.0.0.1:8080/healthz
        if ($LASTEXITCODE -ne 0) { throw 'Standalone liveness failed' }
        if ($case.Service -eq 'bank-a-acl') {
            $response = @(& docker compose -p $case.Project exec -T $case.Service curl --silent --show-error --max-time 10 --write-out '\n%{http_code}' http://127.0.0.1:8080/internal/status)
            if ($LASTEXITCODE -ne 0 -or $response[-1] -ne '503') {
                throw 'Standalone ACL must return 503 without its simulator'
            }
            $body = ($response[0..($response.Count - 2)] -join "`n") | ConvertFrom-Json
            if ($body.error -ne 'Dependency unavailable.') { throw 'Unexpected ACL error contract' }
        }
        Write-Host "PASS standalone $($case.Service)"
    }
    finally {
        & docker compose -p $case.Project down
        Pop-Location
    }
}
