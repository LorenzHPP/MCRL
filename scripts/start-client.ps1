# Build and launch in a separate per-user directory, including on protected Windows folders.
[CmdletBinding()]
param(
    [string] $Jdk = $env:JAVA_HOME,
    [string] $Runtime = (Join-Path $env:LOCALAPPDATA 'MCRL\runtime'),
    [switch] $RepairAssets,
    [ValidateSet('iceboat','parkour','replay')] [string] $Discipline = 'iceboat',
    [ValidateRange(1,65535)] [int] $Port = 47181,
    [ValidateRange(20,120)] [int] $TickRate = 20,
    [ValidateSet('none','flashback','replaymod','iris')] [string] $ReplayAddon = 'none'
)
$ErrorActionPreference = 'Stop'
if (!$Jdk -or !(Test-Path -LiteralPath (Join-Path $Jdk 'bin\javac.exe'))) {
    throw 'Pass -Jdk with the directory of a JDK 21 installation.'
}
$env:JAVA_HOME = (Resolve-Path -LiteralPath $Jdk).Path
$compiler = & (Join-Path $env:JAVA_HOME 'bin\javac.exe') --version
if ($compiler -notmatch '^javac 21[. ]') { throw "Expected JDK 21, found $compiler" }
$source = Split-Path $PSScriptRoot -Parent
$destination = Join-Path $Runtime 'client'
if ($ReplayAddon -ne 'none') {
    if ($Discipline -ne 'replay') { throw 'Replay add-ons require the replay discipline.' }
    $destination = Join-Path $Runtime "viewer-$ReplayAddon"
}
$env:GRADLE_USER_HOME = Join-Path $Runtime 'gradle-cache'
New-Item -ItemType Directory -Force $destination | Out-Null
$sourceCode = Join-Path $source 'src'
$runDir = "run-$Discipline-$Port"
foreach ($name in 'gradle','gradlew','gradlew.bat','build.gradle','settings.gradle','gradle.properties') {
    Copy-Item -LiteralPath (Join-Path $source $name) -Destination $destination -Recurse -Force
}
Push-Location -LiteralPath $destination
try {
    New-Item -ItemType Directory -Force $runDir | Out-Null
    $options = Join-Path $runDir 'options.txt'
    if (!(Test-Path -LiteralPath $options)) {
        @('version:3955','onboardAccessibility:false','pauseOnLostFocus:false','tutorialStep:none',
          'renderDistance:3','simulationDistance:5','enableVsync:false','maxFps:60','soundCategory_master:0.0') |
            Set-Content -Encoding ascii $options
    }
    if ($RepairAssets) {
        $assets = Join-Path $env:GRADLE_USER_HOME 'caches\fabric-loom\assets'
        & python (Join-Path $PSScriptRoot 'verify_assets.py') $assets (Join-Path $env:APPDATA '.minecraft\assets') (Join-Path $env:APPDATA 'ModrinthApp\meta\assets')
        if ($LASTEXITCODE) { throw 'Asset verification failed' }
        & .\gradlew.bat "-PmcrlSourceDir=$sourceCode" "-PmcrlRunDir=$runDir" "-PmcrlRate=$TickRate" "-PmcrlViewerAddon=$ReplayAddon" "-Pdiscipline=$Discipline" "-Pport=$Port" runClient -x downloadAssets
    } else {
        & .\gradlew.bat "-PmcrlSourceDir=$sourceCode" "-PmcrlRunDir=$runDir" "-PmcrlRate=$TickRate" "-PmcrlViewerAddon=$ReplayAddon" "-Pdiscipline=$Discipline" "-Pport=$Port" runClient
    }
    if ($LASTEXITCODE) { throw "Minecraft exited with status $LASTEXITCODE" }
} finally {
    Pop-Location
}
