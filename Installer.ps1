[CmdletBinding()]
param(
    [string]$Sdk,
    [switch]$LicenceSdkAcceptee,
    [switch]$Play,
    [switch]$PlayOnly,
    [string]$Archives,
    [string]$PlayArchive,
    [switch]$Offline
)
$ErrorActionPreference='Stop'
if (-not $LicenceSdkAcceptee) {
    throw 'Lire https://developer.android.com/studio/terms avant de confirmer avec -LicenceSdkAcceptee.'
}
if ($Play -and $PlayOnly) { throw 'Choisir -Play ou -PlayOnly.' }
if ($PlayArchive -and ($Sdk -or -not ($Play -or $PlayOnly))) {
    throw '-PlayArchive requiert -Play ou -PlayOnly, sans -Sdk.'
}
$root=Join-Path $PSScriptRoot 'local'
$venv=Join-Path $root 'venv'
$py=Join-Path $venv 'Scripts\python.exe'
$sdkArgs=@('--accept-sdk-license')
if ($Sdk) {
    $Sdk=(Resolve-Path -LiteralPath $Sdk).Path
    $sdkArgs+=@('--sdk',$Sdk)
} else {
    $Sdk=Join-Path $root 'sdk'
}
if ($Play) { $sdkArgs+='--play' }
if ($PlayOnly) { $sdkArgs+='--play-only' }
if ($Archives) {
    $Archives=(Resolve-Path -LiteralPath $Archives).Path
    $sdkArgs+=@('--archives',$Archives)
}
if ($PlayArchive) { $sdkArgs+=@('--play-archive',(Resolve-Path -LiteralPath $PlayArchive).Path) }
if ($Offline) { $sdkArgs+='--offline' }

Push-Location $PSScriptRoot
try {
    $probe='import sys,tkinter;sys.exit(0 if sys.version_info[:2]==(3,13) and sys.maxsize>2**32 else 1)'
    if (-not (Test-Path -LiteralPath $py -PathType Leaf)) {
        $python=$null
        if (Get-Command py.exe -ErrorAction SilentlyContinue) {
            $python=& py.exe -3.13 -c 'import sys;print(sys.executable)'
            if ($LASTEXITCODE -ne 0) { $python=$null }
        }
        if (-not $python) { $python='python.exe' }
        & $python -c $probe
        if ($LASTEXITCODE -ne 0) { throw 'Python 3.13 x64 avec Tcl/Tk est requis.' }
        & $python -m venv $venv
        if ($LASTEXITCODE -ne 0) { throw 'Creation environnement impossible' }
    }
    & $py -c $probe
    if ($LASTEXITCODE -ne 0) { throw 'Environnement incompatible avec Python 3.13 x64 et Tcl/Tk.' }
    $pipArgs=@('--disable-pip-version-check','install','--only-binary=:all:','-r','requirements.txt')
    if ($Offline) {
        $pipArgs+='--no-index'
        if ($Archives) { $pipArgs+=@('--find-links',$Archives) }
    }
    & $py -m pip @pipArgs
    if ($LASTEXITCODE -ne 0) { throw 'Dependances indisponibles. Hors ligne, fournir les fichiers .whl dans -Archives.' }
    & $py -B -X utf8 sdk.py @sdkArgs
    if ($LASTEXITCODE -ne 0) { throw 'Installation SDK interrompue' }
    & "$Sdk\emulator\emulator.exe" -accel-check
    if ($LASTEXITCODE -ne 0) { throw 'Verifier Windows Hypervisor Platform (WHPX).' }
    & $py -B -X utf8 -c 'import app,display,runtime,sys;display._bindings(sys.argv[1])' $Sdk
    if ($LASTEXITCODE -ne 0) { throw 'Verification des modules impossible' }
    $marker=Join-Path $root 'sdk-path.txt'
    $pending=Join-Path $root ([IO.Path]::GetRandomFileName())
    [IO.File]::WriteAllText($pending,$Sdk)
    [IO.File]::Move($pending,$marker,$true)
    Write-Output 'ArenaLab Emu pret'
} finally {
    Pop-Location
}
