# ---------------------------------------------------------------------------
# Downloads a portable MinGW-w64 GCC toolchain (no admin rights required) so
# `cargo build --release --target x86_64-pc-windows-gnu` can compile
# firecrawl-local on this machine.
#
# Rust's MSVC target needs Visual Studio's linker + Windows SDK (absent here),
# so we cross-compile for the GNU target instead, which only needs gcc.
# ---------------------------------------------------------------------------
$ErrorActionPreference = 'Stop'

$toolroot = 'F:\limeox\Agent\.toolchain'
$tag     = '16.2.0posix-23.1.3-14.0.0-ucrt-r3'
$base    = "https://github.com/brechtsanders/winlibs_mingw/releases/download/$tag"

New-Item -ItemType Directory -Force -Path $toolroot | Out-Null

# Prefer the 106 MB .7z when 7-Zip is present, else the 263 MB .zip.
$sevenZip = @(
    "$env:ProgramFiles\7-Zip\7z.exe",
    "${env:ProgramFiles(x86)}\7-Zip\7z.exe"
) | Where-Object { Test-Path $_ } | Select-Object -First 1

$name = if ($sevenZip) {
    'winlibs-x86_64-posix-seh-gcc-16.2.0-mingw-w64ucrt-14.0.0-r3.7z'
} else {
    'winlibs-x86_64-posix-seh-gcc-16.2.0-mingw-w64ucrt-14.0.0-r3.zip'
}
$archive = Join-Path $toolroot $name

if (-not (Test-Path $archive)) {
    Write-Output "[setup] downloading $name ..."
    curl.exe -L --fail --retry 3 --silent --show-error -o $archive "$base/$name"
    if ($LASTEXITCODE -ne 0) { throw "download failed (curl exit $LASTEXITCODE)" }
}
Write-Output "[setup] archive: {0:N1} MB" -f ((Get-Item $archive).Length / 1MB)

# Verify the publisher's checksum.
$sumFile = "$archive.sha256"
if (-not (Test-Path $sumFile)) {
    curl.exe -L --fail --silent --show-error -o $sumFile "$base/$name.sha256"
}
$expected = ((Get-Content $sumFile -Raw) -split '\s+')[0].ToLower().Trim()
$actual   = (Get-FileHash -Path $archive -Algorithm SHA256).Hash.ToLower()
if ($expected -and $expected -ne $actual) {
    throw "SHA256 mismatch! expected=$expected actual=$actual"
}
Write-Output "[setup] sha256 verified: $actual"

if (Test-Path "$toolroot\mingw64\bin\gcc.exe") {
    Write-Output "[setup] already extracted"
} elseif ($sevenZip) {
    Write-Output "[setup] extracting with 7-Zip ..."
    & $sevenZip x $archive "-o$toolroot" -y | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "7z extraction failed" }
} else {
    Write-Output "[setup] extracting with Expand-Archive (this takes a few minutes) ..."
    Expand-Archive -Path $archive -DestinationPath $toolroot -Force
}

$gcc = "$toolroot\mingw64\bin\gcc.exe"
if (-not (Test-Path $gcc)) { throw "gcc.exe not found at $gcc" }
Write-Output "[setup] OK: $(& $gcc --version | Select-Object -First 1)"
