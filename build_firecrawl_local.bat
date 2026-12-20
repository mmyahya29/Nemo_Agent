@echo off
REM ---------------------------------------------------------------------------
REM Builds Firecrawl Local (firecrawl/apps/local) from source on Windows.
REM
REM Why the GNU target: this machine has no Windows SDK / vcvarsall.bat, so
REM Rust's default x86_64-pc-windows-msvc target cannot link. Instead we use a
REM portable MinGW-w64 GCC (installed by setup_mingw.ps1 into .toolchain\)
REM with the x86_64-pc-windows-gnu target, which needs nothing but gcc.
REM
REM Usage:  build_firecrawl_local.bat
REM Output: firecrawl\apps\local\target\x86_64-pc-windows-gnu\release\firecrawl-local.exe
REM ---------------------------------------------------------------------------
setlocal

set "MINGW=%~dp0.toolchain\mingw64\bin"
if not exist "%MINGW%\gcc.exe" (
    echo [build] ERROR: MinGW not found at %MINGW%.
    echo [build] Run setup_mingw.ps1 first.
    exit /b 1
)

set "PATH=%MINGW%;%USERPROFILE%\.cargo\bin;%PATH%"
set "CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER=x86_64-w64-mingw32-gcc"

where cargo >nul 2>&1
if errorlevel 1 (
    echo [build] ERROR: cargo not found. Install Rust from https://rustup.rs
    exit /b 1
)

cd /d "%~dp0firecrawl\apps\local"
if not exist Cargo.toml (
    echo [build] ERROR: firecrawl\apps\local not found. Clone https://github.com/firecrawl/firecrawl.git first.
    exit /b 1
)

REM Use the GNU *host* toolchain: build scripts and proc-macros are compiled for
REM the host triple, so an MSVC host would still need link.exe + the Windows SDK.
echo [build] Building firecrawl-local for x86_64-pc-windows-gnu (release)...
cargo +stable-x86_64-pc-windows-gnu build --release --target x86_64-pc-windows-gnu
if errorlevel 1 (
    echo [build] FAILED
    exit /b 1
)

echo [build] OK: %CD%\target\x86_64-pc-windows-gnu\release\firecrawl-local.exe
endlocal
