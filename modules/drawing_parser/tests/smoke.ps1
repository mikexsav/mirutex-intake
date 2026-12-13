$ErrorActionPreference = 'Stop'

$exe = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\bin\drawing_parser_cpp.exe'))
if (-not (Test-Path -LiteralPath $exe -PathType Leaf)) {
    $exe = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\build\Release\drawing_parser_cpp.exe'))
}
$pdf = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\samples\test_drawing.pdf'))
$tempRoot = [IO.Path]::GetFullPath($env:TEMP)
$testDir = Join-Path $tempRoot ("drawing_parser_cpp_smoke_" + [guid]::NewGuid().ToString('N'))
$testParent = [IO.Path]::GetFullPath((Split-Path -Parent $testDir))
if ($testParent -ne $tempRoot) { throw 'Refusing to use a temporary path outside the system temp directory.' }
if (-not (Test-Path -LiteralPath $exe -PathType Leaf)) { throw "Build the C++ project first: $exe not found" }
if (-not (Test-Path -LiteralPath $pdf -PathType Leaf)) { throw "Test PDF not found: $pdf" }

New-Item -ItemType Directory -Path $testDir | Out-Null
try {
    $out = Join-Path $testDir 'result.json'
    $containsOut = Join-Path $testDir 'contains.json'
    $hardlink = Join-Path $testDir 'input-alias.json'
    $invalidPdf = Join-Path $testDir 'invalid.pdf'
    $unicodePdf = Join-Path $testDir 'проверка_чертежа.pdf'

    & $exe $pdf 'Вал 1' 'Вал 1-01' 'Вал 1-02' '--out' $out
    if ($LASTEXITCODE -ne 0) { throw "Parser exited with code $LASTEXITCODE" }
    $data = Get-Content -LiteralPath $out -Raw -Encoding utf8 | ConvertFrom-Json
    if ($data.pages -ne 2) { throw "Expected 2 pages, got $($data.pages)" }
    $baseHits = @($data.matches | Where-Object query -eq 'Вал 1')
    $suffixHits = @($data.matches | Where-Object query -eq 'Вал 1-01')
    if ($baseHits.Count -ne 2) { throw "Expected 2 exact base matches, got $($baseHits.Count)" }
    if ($suffixHits.Count -ne 1) { throw "Expected 1 exact suffix match, got $($suffixHits.Count)" }
    if (@($baseHits | Where-Object match_type -ne 'exact_line').Count -gt 0) { throw 'Wrong exact match type' }
    if (@($baseHits | Where-Object { $_.text -match 'Вал 1-0\d' }).Count -gt 0) {
        throw 'Base identifier was confused with an execution suffix'
    }
    if (-not ($data.identified_variants.identifier -contains 'Вал 1-03')) { throw 'Execution Вал 1-03 was not extracted' }
    if (@($data.dimension_candidates).Count -eq 0) { throw 'No dimension candidates were extracted' }
    if (-not (@($data.material_candidates | Where-Object { $_.text -match 'сталь 45' }).Count)) {
        throw 'The steel 45 material line was not extracted'
    }
    if (-not (@($data.technical_notes | Where-Object { $_.text -match 'шероховатость' }).Count)) {
        throw 'The roughness technical note was not extracted'
    }
    if (@($data.dimension_candidates | Where-Object { $_.context -match 'Вал 1-0[123]' }).Count -gt 0) {
        throw 'Execution numbers leaked into dimension candidates'
    }
    foreach ($hit in $data.matches) {
        if ($hit.normalized_bbox.Count -ne 4 -or
            @($hit.normalized_bbox | Where-Object { $_ -lt 0 -or $_ -gt 1 }).Count -gt 0) {
            throw "Invalid normalized coordinates for $($hit.query)"
        }
    }

    & $exe $pdf 'Обозначение исполнения' '--contains' '--out' $containsOut
    if ($LASTEXITCODE -ne 0) { throw 'Substring search failed' }
    $containsData = Get-Content -LiteralPath $containsOut -Raw -Encoding utf8 | ConvertFrom-Json
    if (-not (@($containsData.matches | Where-Object { $_.text -match 'Вал 1-02' }).Count)) {
        throw 'Substring search missed the execution row'
    }
    if (@($containsData.matches | Where-Object match_type -ne 'line_contains').Count -gt 0) {
        throw 'Substring search returned the wrong match type'
    }

    Copy-Item -LiteralPath $pdf -Destination $unicodePdf
    & $exe $unicodePdf 'Вал 1' '--out' (Join-Path $testDir 'unicode.json')
    if ($LASTEXITCODE -ne 0) { throw 'Unicode input path failed' }

    New-Item -ItemType HardLink -Path $hardlink -Target $pdf | Out-Null
    $originalHash = (Get-FileHash -LiteralPath $pdf -Algorithm SHA256).Hash
    $null = & $exe $pdf 'Вал 1' '--out' $hardlink 2>$null
    if ($LASTEXITCODE -eq 0) { throw 'Hard-link alias to input PDF was not rejected' }
    if ((Get-FileHash -LiteralPath $pdf -Algorithm SHA256).Hash -ne $originalHash) {
        throw 'Input PDF changed during the output-alias check'
    }

    [IO.File]::WriteAllText($invalidPdf, 'not a PDF')
    $null = & $exe $invalidPdf 'query' 2>$null
    if ($LASTEXITCODE -eq 0) { throw 'Malformed PDF was accepted' }

    $null = & $exe $pdf 'query' '--unknown-option' 2>$null
    if ($LASTEXITCODE -eq 0) { throw 'Unknown command-line option was accepted' }

    $null = & $exe $pdf 'query' '--out' $out '--out' $containsOut 2>$null
    if ($LASTEXITCODE -eq 0) { throw 'Repeated --out option was accepted' }

    $manyQueries = 1..33 | ForEach-Object { "query$_" }
    $null = & $exe $pdf @manyQueries 2>$null
    if ($LASTEXITCODE -eq 0) { throw 'More than 32 search queries were accepted' }

    $longQuery = 'x' * 513
    $null = & $exe $pdf $longQuery 2>$null
    if ($LASTEXITCODE -eq 0) { throw 'A query longer than 512 bytes was accepted' }

    $null = & $exe $pdf 'query' '--out' (Join-Path $testDir 'result.txt') 2>$null
    if ($LASTEXITCODE -eq 0) { throw 'A non-JSON output extension was accepted' }

    Write-Host 'Smoke checks passed: parsing, suffix precision, coordinates, extraction, Unicode paths, malformed input, CLI validation, and source-file alias protection.'
}
finally {
    if (Test-Path -LiteralPath $testDir) {
        Remove-Item -LiteralPath $testDir -Recurse -Force
    }
}
