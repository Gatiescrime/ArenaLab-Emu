[CmdletBinding()]
param([string]$Sdk,[switch]$LicenceSdkAcceptee)
$ErrorActionPreference='Stop'
if(-not $LicenceSdkAcceptee) {
    throw 'Lire https://developer.android.com/studio/terms avant de confirmer avec -LicenceSdkAcceptee.'
}
$root=Join-Path $PSScriptRoot 'local'
$venv=Join-Path $root 'venv'
$py=Join-Path $venv 'Scripts\python.exe'
if ($Sdk) {$Sdk=(Resolve-Path -LiteralPath $Sdk).Path}
Push-Location $PSScriptRoot
try {
    if(-not(Test-Path -LiteralPath $py)){
        & python -c "import sys,tkinter;sys.exit(0 if sys.version_info[:2]==(3,13) and sys.maxsize>2**32 else 1)"
        if($LASTEXITCODE -ne 0){throw 'Python 3.13 x64 avec Tcl/Tk est requis.'}
        & python -m venv $venv
        if($LASTEXITCODE -ne 0){throw 'Creation environnement impossible'}
    }
    & $py -m pip --disable-pip-version-check install --only-binary=:all: -r requirements.txt
    if($LASTEXITCODE -ne 0){throw 'Dependances indisponibles'}
    if(-not $Sdk){
        & $py -B -X utf8 sdk.py --accept-sdk-license
        if($LASTEXITCODE -ne 0){throw 'Installation SDK interrompue'}
        $Sdk=Join-Path $root 'sdk'
    }
    foreach($name in 'emulator\emulator.exe','emulator\lib\emulator_controller.proto','platform-tools\adb.exe','system-images\android-36\default\x86_64\system.img'){
        if(-not (Test-Path -LiteralPath (Join-Path $Sdk $name) -PathType Leaf)){throw "SDK incomplet ($name)"}
    }
    [IO.File]::WriteAllText("$root\sdk-path.txt",$Sdk)
    & "$Sdk\emulator\emulator.exe" -accel-check
    if($LASTEXITCODE -ne 0){throw 'Verifier Windows Hypervisor Platform (WHPX).'}
    & $py -B -X utf8 -c "import app,display,runtime;display._bindings(runtime.status('portrait')['sdk']);print('ArenaLab Emu pret')"
    if($LASTEXITCODE -ne 0){throw 'Verification des modules impossible'}
} finally {
    Pop-Location
}
