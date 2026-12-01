<#
.SYNOPSIS
  DEV-ONLY. Builds the isolated-edit probe's entry and stages it as its own SW-Agent development extension
  (gear-generator-isoedit), beside the SAME release GearGenerator.Worker.dll and GearGenerator.Jobs.dll the production
  development package holds. The production package and the repository's extension.json are only read.

.DESCRIPTION
  1. Reads the production development package (-ProductionPackage, staged by
     csharp\GearGenerator.Worker\stage-dev-package.ps1): its extension.json must be id gear-generator with the
     part.build and part.read entries, and its worker\ exactly GearGenerator.Worker.dll and GearGenerator.Jobs.dll.
  2. Builds probe\csharp\qualification\GearGenerator.Qualification against those two files (GearWorkerDir).
  3. Stages -Package: worker\GearGenerator.Qualification.dll plus byte-identical copies of the production
     GearGenerator.Worker.dll and GearGenerator.Jobs.dll (SHA-256 checked after the copy), and an extension.json
     GENERATED here from the production manifest: id gear-generator-isoedit, a development-only name, worker.assembly
     worker/GearGenerator.Qualification.dll, and one entry, qualification.isolated-edit
     (GearGenerator.Qualification.IsolatedEditEntry; effects edits-open-document; newDocument part; preferences as the
     production part.build entry declares them). requires, frontend (so its service stays "gear-generator") and
     version are the production manifest's. No part.read entry: the read after the edit is the production package's.
  Never edits SW-Agent's settings, never starts or stops SW-Agent, never touches SolidWorks. The coordinator maps
  developmentExtensions."gear-generator-isoedit" to -Package (beside "gear-generator" -> the production package),
  with Developer extensions on, and recycles a worker that loaded an earlier copy.

.PARAMETER ProductionPackage
  The production development package. Default: $env:TEMP\gear-m1-dev-package.
.PARAMETER Package
  Where to stage the probe's package. Must be absent or hold only what this script stages. Default:
  $env:TEMP\gear-m1-isoedit-package.
.PARAMETER SwAgentReferenceDir
  SwAgent.Extensions.dll and SwAgent.Kit.dll. Default: the SwAgentReferenceDir environment variable.
.PARAMETER SwInteropDir
  SolidWorks 2024's api\redist. Default: the SwInteropDir environment variable, then the project's default.
.PARAMETER ArtifactsPath
  Where dotnet puts bin and obj. Default: $env:TEMP\gear-m1-isoedit\artifacts.
.PARAMETER Summary
  Optional path of a JSON file written with what was staged (hashes, paths, the generated manifest). Never over a file.
#>
[CmdletBinding()]
param(
    [string]$ProductionPackage = (Join-Path $env:TEMP 'gear-m1-dev-package'),
    [string]$Package = (Join-Path $env:TEMP 'gear-m1-isoedit-package'),
    [string]$SwAgentReferenceDir = $env:SwAgentReferenceDir,
    [string]$SwInteropDir = $env:SwInteropDir,
    [string]$ArtifactsPath = (Join-Path $env:TEMP 'gear-m1-isoedit\artifacts'),
    [ValidateSet('Release', 'Debug')][string]$Configuration = 'Release',
    [string]$Summary = ''
)
$ErrorActionPreference = 'Stop'

$ExtensionId = 'gear-generator-isoedit'
$EntryName = 'qualification.isolated-edit'
$EntryType = 'GearGenerator.Qualification.IsolatedEditEntry'
$Shared = @('GearGenerator.Worker.dll', 'GearGenerator.Jobs.dll')
$Own = 'GearGenerator.Qualification.dll'

function Get-Sha256([string]$Path) {
    # .NET's SHA256, not Get-FileHash: that cmdlet is missing from some Windows PowerShell sessions.
    $bytes = [System.IO.File]::ReadAllBytes($Path)
    -join ([System.Security.Cryptography.SHA256]::Create().ComputeHash($bytes) | ForEach-Object { $_.ToString('x2') })
}

if (-not $SwAgentReferenceDir) {
    throw 'Set -SwAgentReferenceDir (or the SwAgentReferenceDir environment variable) to a folder holding SwAgent.Extensions.dll and SwAgent.Kit.dll.'
}
$ProductionPackage = [System.IO.Path]::GetFullPath($ProductionPackage)
$Package = [System.IO.Path]::GetFullPath($Package)
if ($Package.TrimEnd('\') -ieq $ProductionPackage.TrimEnd('\')) { throw 'The probe package must not be the production package.' }

# 1. the production package, only read
$prodManifestPath = Join-Path $ProductionPackage 'extension.json'
$prodWorker = Join-Path $ProductionPackage 'worker'
if (-not (Test-Path -LiteralPath $prodManifestPath -PathType Leaf)) { throw "No extension.json in ${ProductionPackage}: stage the production package first (stage-dev-package.ps1)." }
$prodManifestText = [System.IO.File]::ReadAllText($prodManifestPath)
$prod = $prodManifestText | ConvertFrom-Json
if ($prod.id -ne 'gear-generator') { throw "The production package's manifest is '$($prod.id)', not gear-generator." }
$prodEntries = @($prod.worker.entries | ForEach-Object { $_.name })
if (($prodEntries -join ',') -ne 'part.build,part.read') { throw "The production manifest's entries are '$($prodEntries -join ',')', not part.build,part.read." }
$build = @($prod.worker.entries | Where-Object { $_.name -eq 'part.build' })[0]
$prodFiles = @(Get-ChildItem -LiteralPath $prodWorker -Force | ForEach-Object { $_.Name } | Sort-Object)
if (($prodFiles -join ',') -ne (($Shared | Sort-Object) -join ',')) { throw "The production worker folder holds '$($prodFiles -join ',')', not exactly $($Shared -join ' and ')." }
$prodHashes = @{}
foreach ($dll in $Shared) { $prodHashes[$dll] = Get-Sha256 (Join-Path $prodWorker $dll) }

# 2. build against those exact files
$project = Join-Path $PSScriptRoot 'GearGenerator.Qualification\GearGenerator.Qualification.csproj'
$arguments = @('build', $project, '-c', $Configuration, '--artifacts-path', $ArtifactsPath, '-nologo',
               "-p:SwAgentReferenceDir=$SwAgentReferenceDir", "-p:GearWorkerDir=$prodWorker")
if ($SwInteropDir) { $arguments += "-p:SwInteropDir=$SwInteropDir" }
& dotnet @arguments
if ($LASTEXITCODE -ne 0) { throw "Building GearGenerator.Qualification failed (exit $LASTEXITCODE)." }
$output = Join-Path $ArtifactsPath ("bin\GearGenerator.Qualification\" + $Configuration.ToLowerInvariant())
if (-not (Test-Path -LiteralPath (Join-Path $output $Own) -PathType Leaf)) { throw "The build left no $Own in $output." }

# 3. stage
$worker = Join-Path $Package 'worker'
$expected = @($Shared + $Own)
if (Test-Path -LiteralPath $Package) {
    $unexpected = @(Get-ChildItem -LiteralPath $Package -Force | Where-Object { -not (($_.PSIsContainer -and $_.Name -eq 'worker') -or (-not $_.PSIsContainer -and $_.Name -eq 'extension.json')) })
    if (Test-Path -LiteralPath $worker) {
        $unexpected += @(Get-ChildItem -LiteralPath $worker -Force | Where-Object { $_.PSIsContainer -or $expected -notcontains $_.Name })
    }
    if ($unexpected.Count) { throw "The staging folder already contains other entries. Choose a new package directory. First entry: $($unexpected[0].Name)" }
}
New-Item -ItemType Directory -Force -Path $worker | Out-Null
Copy-Item -LiteralPath (Join-Path $output $Own) -Destination $worker -Force
foreach ($dll in $Shared) {
    Copy-Item -LiteralPath (Join-Path $prodWorker $dll) -Destination $worker -Force
    $copied = Get-Sha256 (Join-Path $worker $dll)
    if ($copied -ne $prodHashes[$dll]) { throw "$dll in $worker is not the production package's (sha256 $copied, production $($prodHashes[$dll]))." }
}

$entry = [ordered]@{
    name        = $EntryName
    type        = $EntryType
    effects     = @('edits-open-document')
    newDocument = @('part')
    preferences = @($build.preferences)
}
$manifest = [ordered]@{
    schema      = $prod.schema
    id          = $ExtensionId
    name        = 'Gear Generator isolated-edit qualification (development only)'
    version     = $prod.version
    publisher   = $prod.publisher
    description = 'DEV-ONLY M1 qualification probe: runs the unchanged gear-generator part.build entry in a new part, then edits No. of Teeth in that same part. Never installed; never in the production manifest.'
    requires    = $prod.requires
    verifiedOn  = @()
    toolPrefix  = 'gearqual_'
    worker      = [ordered]@{ assembly = "worker/$Own"; entries = @($entry) }
    frontend    = $prod.frontend
    tools       = $prod.tools
}
$manifestText = $manifest | ConvertTo-Json -Depth 8
[System.IO.File]::WriteAllText((Join-Path $Package 'extension.json'), $manifestText, (New-Object System.Text.UTF8Encoding($false)))

$staged = [ordered]@{
    schema            = 'gear-generator/m1-isolated-edit-stage'
    schemaVersion     = 1
    extension         = $ExtensionId
    entry             = $EntryName
    package           = $Package
    productionPackage = $ProductionPackage
    productionManifestSha256 = Get-Sha256 $prodManifestPath
    files             = [ordered]@{}
}
Write-Host "Staged the $ExtensionId development copy in $Package"
foreach ($file in @('extension.json') + ($expected | ForEach-Object { "worker\$_" })) {
    $hash = Get-Sha256 (Join-Path $Package $file)
    $staged.files[$file.Replace('\', '/')] = $hash
    Write-Host "  $file  sha256 $hash"
}
foreach ($dll in $Shared) { Write-Host "  worker\$dll is byte-identical to $prodWorker\$dll" }
if ($Summary) {
    if (Test-Path -LiteralPath $Summary) { throw "$Summary exists already; the summary is never written over a file." }
    [System.IO.File]::WriteAllText($Summary, ($staged | ConvertTo-Json -Depth 6), (New-Object System.Text.UTF8Encoding($false)))
    Write-Host "Summary: $Summary"
}
Write-Host "SW-Agent loads it when Developer extensions is on and settings.json maps developmentExtensions.""$ExtensionId"" to this folder (beside ""gear-generator"" -> $ProductionPackage); recycle a worker that loaded an earlier copy."
