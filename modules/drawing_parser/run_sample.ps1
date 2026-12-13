$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$exe = Join-Path $PSScriptRoot 'bin\drawing_parser_cpp.exe'
if (-not (Test-Path -LiteralPath $exe -PathType Leaf)) {
    $exe = Join-Path $PSScriptRoot 'build\Release\drawing_parser_cpp.exe'
}
$pdf = Join-Path $PSScriptRoot 'samples\test_drawing.pdf'
$results = Join-Path $PSScriptRoot 'results'
New-Item -ItemType Directory -Path $results -Force | Out-Null
$out = Join-Path $results 'test_drawing_results.json'
& $exe $pdf 'Вал 1' 'Вал 1-01' 'Вал 1-02' '--out' $out
if ($LASTEXITCODE -ne 0) { throw "Parser failed with exit code $LASTEXITCODE" }
Write-Host "Result: $out"
