param([switch] $Check)
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$templateRoot = Join-Path $projectRoot 'observability/dotnet'
foreach ($project in (Get-ChildItem (Join-Path $projectRoot 'services') -Recurse -Filter *.csproj)) {
    $destination = Join-Path $project.DirectoryName 'Observability'
    $templates = @('ServiceLogging.cs')
    if ($project.BaseName -ne 'JobsAndReporting') {
        $templates += @('ExceptionLoggingMiddleware.cs', 'CorrelationHandler.cs')
    }
    foreach ($template in $templates) {
        $source = Join-Path $templateRoot $template
        $target = Join-Path $destination $template
        if ($Check) {
            $expected = (Get-Content -LiteralPath $source -Raw).Replace("`r`n", "`n").TrimEnd()
            $actual = (Get-Content -LiteralPath $target -Raw).Replace("`r`n", "`n").TrimEnd()
            if ($expected -cne $actual) { throw "Observability template drift: $target" }
        }
        else {
            New-Item -ItemType Directory -Force -Path $destination | Out-Null
            Copy-Item -LiteralPath $source -Destination $target
        }
    }
}
Write-Host 'Observability templates are synchronized.'
