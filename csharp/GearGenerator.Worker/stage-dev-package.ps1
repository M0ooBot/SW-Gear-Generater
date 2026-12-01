<#
.SYNOPSIS
  Builds GearGenerator.Worker and stages it as SW-Agent's development copy of the gear-generator extension.

.DESCRIPTION
  A development copy is a folder holding extension.json and worker\ (SPEC/09 X2). SW-Agent loads it only while its
  Developer extensions switch is on and its settings.json names the folder under developmentExtensions."gear-generator".
  This script never edits SW-Agent's settings, never starts or stops SW-Agent, and never touches SolidWorks: the person
  or coordinator running the live job does that.

  SW-Agent refuses a worker folder that holds anything but managed IL DLLs, or a DLL that shadows SwAgent.* or
  SolidWorks.Interop.* (WorkerLibraryFiles.Resolve), so worker\ gets exactly GearGenerator.Worker.dll and
  GearGenerator.Jobs.dll, and the script refuses a folder containing unrelated files. A worker that already loaded an earlier copy must
  be recycled before it loads changed files.

.PARAMETER SwAgentReferenceDir
  A folder holding SwAgent.Extensions.dll and SwAgent.Kit.dll (an installed app's worker folder, or a build of
  SW-Agent's src\SwAgent.Extensions). Default: the SwAgentReferenceDir environment variable.

.PARAMETER SwInteropDir
  SolidWorks 2024's api\redist folder. Default: the SwInteropDir environment variable, then the project's default.

.PARAMETER Package
  The development folder to stage into. Default: $env:TEMP\gear-m1-dev-package.

.PARAMETER ArtifactsPath
  Where dotnet puts bin and obj. Default: $env:TEMP\gear-m1-worker\artifacts.
#>
[CmdletBinding()]
param(
    [string]$SwAgentReferenceDir = $env:SwAgentReferenceDir,
    [string]$SwInteropDir = $env:SwInteropDir,
    [string]$Package = (Join-Path $env:TEMP 'gear-m1-dev-package'),
    [string]$ArtifactsPath = (Join-Path $env:TEMP 'gear-m1-worker\artifacts'),
    [ValidateSet('Release', 'Debug')][string]$Configuration = 'Release'
)
$ErrorActionPreference = 'Stop'

if (-not $SwAgentReferenceDir) {
    throw 'Set -SwAgentReferenceDir (or the SwAgentReferenceDir environment variable) to a folder holding SwAgent.Extensions.dll and SwAgent.Kit.dll.'
}
$project = Join-Path $PSScriptRoot 'GearGenerator.Worker.csproj'
$arguments = @('build', $project, '-c', $Configuration, '--artifacts-path', $ArtifactsPath, '-nologo',
               "-p:SwAgentReferenceDir=$SwAgentReferenceDir")
if ($SwInteropDir) { $arguments += "-p:SwInteropDir=$SwInteropDir" }
& dotnet @arguments
if ($LASTEXITCODE -ne 0) { throw "Building GearGenerator.Worker failed (exit $LASTEXITCODE)." }

$output = Join-Path $ArtifactsPath ("bin\GearGenerator.Worker\" + $Configuration.ToLowerInvariant())
$dlls = @('GearGenerator.Worker.dll', 'GearGenerator.Jobs.dll')
foreach ($dll in $dlls) {
    if (-not (Test-Path -LiteralPath (Join-Path $output $dll) -PathType Leaf)) {
        throw "The build left no $dll in $output."
    }
}

# The worker refuses a job when GearGenerator.Jobs.dll was built apart from it (Entries.LibraryMismatch, read at run
# time); refuse to stage such a pair, or one whose version is not the manifest's, before anything is copied.
$manifestVersion = (Get-Content -LiteralPath (Join-Path $PSScriptRoot 'extension.json') -Raw | ConvertFrom-Json).version
foreach ($dll in $dlls) {
    $v = [System.Reflection.AssemblyName]::GetAssemblyName((Join-Path $output $dll)).Version
    $version = '{0}.{1}.{2}' -f $v.Major, $v.Minor, [Math]::Max(0, $v.Build)
    if ($version -ne $manifestVersion) {
        throw "$dll is version $version but extension.json says $manifestVersion; the worker and its manifest were built apart."
    }
}

$worker = Join-Path $Package 'worker'
New-Item -ItemType Directory -Force -Path $worker | Out-Null
$unexpected = @(Get-ChildItem -LiteralPath $worker -Force | Where-Object { $_.PSIsContainer -or $dlls -notcontains $_.Name })
if ($unexpected.Count) {
    throw "The staging folder already contains other entries. Choose a new package directory. First entry: $($unexpected[0].Name)"
}
foreach ($dll in $dlls) { Copy-Item -LiteralPath (Join-Path $output $dll) -Destination $worker -Force }
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'extension.json') -Destination $Package -Force

Write-Host "Staged the gear-generator development copy in $Package"
foreach ($file in @('extension.json') + ($dlls | ForEach-Object { "worker\$_" })) {
    # .NET's SHA256, not Get-FileHash: that cmdlet is missing from some Windows PowerShell sessions.
    $bytes = [System.IO.File]::ReadAllBytes((Join-Path $Package $file))
    $hash = -join ([System.Security.Cryptography.SHA256]::Create().ComputeHash($bytes) | ForEach-Object { $_.ToString('x2') })
    Write-Host "  $file  sha256 $hash"
}
Write-Host 'SW-Agent loads it when Developer extensions is on and settings.json maps developmentExtensions."gear-generator" to this folder; recycle a worker that loaded an earlier copy.'
