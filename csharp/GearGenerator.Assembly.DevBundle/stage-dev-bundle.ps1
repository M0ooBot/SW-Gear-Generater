<#
.SYNOPSIS
  Builds GearGenerator.Assembly.DevBundle and stages it as SW-Agent's development copy of the extension
  gear-generator-m2-dev, in a folder of its own.

.DESCRIPTION
  A development copy is a folder holding extension.json and worker\ (SPEC/09 X2). SW-Agent loads it only while its
  Developer extensions switch is on and its settings.json names the folder under
  developmentExtensions."gear-generator-m2-dev". Its frontend.service is "gear-generator", so the gear server that
  submits the M1 part jobs may submit this bundle's jobs too (ExtensionJobs.ReadInvocation).

  This bundle does not touch the production M1 copy: not csharp\GearGenerator.Worker\extension.json, not
  stage-dev-package.ps1, not its package folder (gear-generator). The script refuses to stage into a folder whose
  extension.json is another extension's, or into the M1 script's default folder.

  This script never edits SW-Agent's settings, never starts or stops SW-Agent, and never touches SolidWorks: the
  person or coordinator running the live jobs does that. A worker that already loaded an earlier copy must be recycled
  before it loads changed files.

  worker\ gets exactly the IL DLLs below, built together; anything else in it is refused (SW-Agent refuses a worker
  folder with an unexpected file, a non-IL file, or a DLL that shadows SwAgent.* or SolidWorks.Interop.*).

.PARAMETER SwAgentReferenceDir
  A folder holding SwAgent.Extensions.dll and SwAgent.Kit.dll. Default: the SwAgentReferenceDir environment variable.

.PARAMETER SwInteropDir
  SolidWorks 2024's api\redist folder. Default: the SwInteropDir environment variable, then the project's default.

.PARAMETER Package
  The development folder to stage into. Default: $env:TEMP\gear-m2-dev-bundle.

.PARAMETER ArtifactsPath
  Where dotnet puts bin and obj. Default: $env:TEMP\gear-m2-dev-bundle-build\artifacts.
#>
[CmdletBinding()]
param(
    [string]$SwAgentReferenceDir = $env:SwAgentReferenceDir,
    [string]$SwInteropDir = $env:SwInteropDir,
    [string]$Package = (Join-Path $env:TEMP 'gear-m2-dev-bundle'),
    [string]$ArtifactsPath = (Join-Path $env:TEMP 'gear-m2-dev-bundle-build\artifacts'),
    [ValidateSet('Release', 'Debug')][string]$Configuration = 'Release'
)
$ErrorActionPreference = 'Stop'

$extensionId = 'gear-generator-m2-dev'
$dlls = @(
    'GearGenerator.Assembly.DevBundle.dll',   # the manifest's worker.assembly: the entry types
    'GearGenerator.Assembly.Worker.dll',      # assembly.build / edit / read over the SolidWorks interop
    'GearGenerator.Assembly.dll',             # the assembly reader, interpreter and turn test (pure)
    'GearGenerator.Worker.dll',               # part.build / part.read, unchanged
    'GearGenerator.Jobs.dll',                 # the part reader and interpreter (pure)
    'GearGenerator.Locators.dll'              # assembly.locators, unchanged
)

if (-not $SwAgentReferenceDir) {
    throw 'Set -SwAgentReferenceDir (or the SwAgentReferenceDir environment variable) to a folder holding SwAgent.Extensions.dll and SwAgent.Kit.dll.'
}
$m1Default = [System.IO.Path]::GetFullPath((Join-Path $env:TEMP 'gear-m1-dev-package'))
$target = [System.IO.Path]::GetFullPath($Package)
if ($target.TrimEnd('\') -ieq $m1Default.TrimEnd('\')) {
    throw "$Package is the M1 part package's folder (stage-dev-package.ps1); stage this bundle into a folder of its own."
}
$existing = Join-Path $target 'extension.json'
if (Test-Path -LiteralPath $existing -PathType Leaf) {
    $id = (Get-Content -LiteralPath $existing -Raw | ConvertFrom-Json).id
    if ($id -ne $extensionId) {
        throw "$Package already holds the extension '$id'; this bundle is '$extensionId'. Choose a new package directory."
    }
}

$manifestPath = Join-Path $PSScriptRoot 'extension.json'
$manifest = Get-Content -LiteralPath $manifestPath -Raw | ConvertFrom-Json
if ($manifest.id -ne $extensionId -or $manifest.worker.assembly -ne "worker/$($dlls[0])") {
    throw "extension.json is not the $extensionId bundle's manifest (id '$($manifest.id)', worker '$($manifest.worker.assembly)')."
}

$project = Join-Path $PSScriptRoot 'GearGenerator.Assembly.DevBundle.csproj'
$arguments = @('build', $project, '-c', $Configuration, '--artifacts-path', $ArtifactsPath, '-nologo',
               "-p:SwAgentReferenceDir=$SwAgentReferenceDir")
if ($SwInteropDir) { $arguments += "-p:SwInteropDir=$SwInteropDir" }
& dotnet @arguments
if ($LASTEXITCODE -ne 0) { throw "Building GearGenerator.Assembly.DevBundle failed (exit $LASTEXITCODE)." }

$output = Join-Path $ArtifactsPath ("bin\GearGenerator.Assembly.DevBundle\" + $Configuration.ToLowerInvariant())
foreach ($dll in $dlls) {
    if (-not (Test-Path -LiteralPath (Join-Path $output $dll) -PathType Leaf)) {
        throw "The build left no $dll in $output."
    }
}
foreach ($shared in @(Get-ChildItem -LiteralPath $output -Filter '*.dll' | Where-Object { $_.Name -like 'SwAgent.*' -or $_.Name -like 'SolidWorks.Interop.*' })) {
    throw "The build copied $($shared.Name) to $output; SW-Agent refuses a worker folder that shadows it."
}

# Every DLL is the manifest's version, so the worker's run-time checks (AssemblyEntryHost.LibraryMismatch,
# GearEntry.LibraryMismatch) find one build.
foreach ($dll in $dlls) {
    $v = [System.Reflection.AssemblyName]::GetAssemblyName((Join-Path $output $dll)).Version
    $version = '{0}.{1}.{2}' -f $v.Major, $v.Minor, [Math]::Max(0, $v.Build)
    if ($version -ne $manifest.version) {
        throw "$dll is version $version but extension.json says $($manifest.version); the bundle was built apart."
    }
}
# Every declared entry type is in the entry DLL (SW-Agent checks the same, by metadata, when it loads the bundle).
$entryTypes = @($manifest.worker.entries | ForEach-Object { $_.type })
$bytes = [System.IO.File]::ReadAllBytes((Join-Path $output $dlls[0]))
$text = [System.Text.Encoding]::UTF8.GetString($bytes)
foreach ($type in $entryTypes) {
    $short = $type.Substring($type.LastIndexOf('.') + 1)
    if (-not $text.Contains($short)) { throw "The entry type $type is not in $($dlls[0])." }
}

$worker = Join-Path $target 'worker'
New-Item -ItemType Directory -Force -Path $worker | Out-Null
$unexpected = @(Get-ChildItem -LiteralPath $worker -Force | Where-Object { $_.PSIsContainer -or $dlls -notcontains $_.Name })
if ($unexpected.Count) {
    throw "The staging folder's worker\ holds other entries. Choose a new package directory. First entry: $($unexpected[0].Name)"
}
$others = @(Get-ChildItem -LiteralPath $target -Force | Where-Object { $_.Name -ne 'worker' -and $_.Name -ne 'extension.json' })
if ($others.Count) {
    throw "The staging folder holds other entries. Choose a new package directory. First entry: $($others[0].Name)"
}
foreach ($dll in $dlls) { Copy-Item -LiteralPath (Join-Path $output $dll) -Destination $worker -Force }
Copy-Item -LiteralPath $manifestPath -Destination $target -Force

Write-Host "Staged the $extensionId development bundle in $target"
foreach ($file in @('extension.json') + ($dlls | ForEach-Object { "worker\$_" })) {
    # .NET's SHA256, not Get-FileHash: that cmdlet is missing from some Windows PowerShell sessions.
    $hashBytes = [System.IO.File]::ReadAllBytes((Join-Path $target $file))
    $hash = -join ([System.Security.Cryptography.SHA256]::Create().ComputeHash($hashBytes) | ForEach-Object { $_.ToString('x2') })
    Write-Host "  $file  sha256 $hash"
}
Write-Host "SW-Agent loads it when Developer extensions is on and settings.json maps developmentExtensions.`"$extensionId`" to this folder; recycle a worker that loaded an earlier copy."
