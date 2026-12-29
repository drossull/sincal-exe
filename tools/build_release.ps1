[CmdletBinding()]
param(
    [string]$CertificateSubject = 'Gonzalo Mardones',
    [string]$CertificateThumbprint = '',
    [string]$InnoSetupPath = '',
    [string]$AutoCAD2025SdkDir = (Join-Path $env:ProgramFiles 'Autodesk\AutoCAD 2025'),
    [switch]$SkipSigning,
    [switch]$DesktopWeb = $true,
    [switch]$SkipPasarelaModule,
    [switch]$CleanBuild
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'build_components.ps1')

if (-not $DesktopWeb) {
    throw 'Las releases de SINCAL usan la interfaz web. No se permite sustituirla por el arranque Tk.'
}

function Write-Step([string]$Message) {
    Write-Host "`n=== $Message ===" -ForegroundColor Cyan
}

function Get-ProjectRoot {
    return (Split-Path -Parent $PSScriptRoot)
}

function Read-Version([string]$ProjectRoot) {
    $versionJson = Join-Path $ProjectRoot 'version.json'
    $data = Get-Content $versionJson -Raw | ConvertFrom-Json
    return [string]$data.version
}

function Assert-VersionConsistency([string]$ProjectRoot, [string]$Version) {
    $installerPath = Join-Path $ProjectRoot 'packaging\windows\SINCAL_Installer.iss'
    $installer = Get-Content $installerPath -Raw
    $normalizedVersion = $Version.TrimStart('v', 'V')
    if ($Version -notmatch '^v\d+\.\d+\.\d+$') {
        throw "La versión '$Version' no cumple el formato vMAJOR.MINOR.PATCH."
    }
    if ($installer -notmatch '#error AppVersion must be supplied by the build script\.') {
        throw 'packaging/windows/SINCAL_Installer.iss no está parametrizado para AppVersion.'
    }
    if ($installer -notmatch '#error AppVersionTag must be supplied by the build script\.') {
        throw 'packaging/windows/SINCAL_Installer.iss no está parametrizado para AppVersionTag.'
    }
    foreach ($define in @(
        'AppPayloadUrl', 'AppPayloadHash', 'AppPayloadSize',
        'PluginPayloadUrl', 'PluginPayloadHash', 'PluginPayloadSize',
        'PasarelaPayloadUrl', 'PasarelaPayloadHash', 'PasarelaPayloadSize'
    )) {
        if ($installer -notmatch ("#error " + [regex]::Escape($define) + " must be supplied by the build script\.")) {
            throw "SINCAL_Installer.iss no está parametrizado para $define."
        }
    }

    $bundle = Get-Content (Join-Path $ProjectRoot 'cad-packages\Autodesk\SINCAL.bundle\PackageContents.xml') -Raw
    if ($bundle -notmatch ('AppVersion="' + [regex]::Escape($normalizedVersion) + '"')) {
        throw "PackageContents.xml no coincide con la versión $normalizedVersion."
    }

    $plugin = Get-Content (Join-Path $ProjectRoot 'src\Sincal.AutoCAD2025\PluginEntry.cs') -Raw
    if ($plugin -notmatch ('release ' + [regex]::Escape($normalizedVersion))) {
        throw "PluginEntry.cs no muestra la versión técnica $normalizedVersion."
    }

    $updateConfig = Get-Content (Join-Path $ProjectRoot 'sincal\update_config.py') -Raw
    if ($updateConfig -notmatch 'DISTRIBUTION_REPOSITORY\s*=\s*"sincal-updates"') {
        throw 'El canal público no apunta a drossull/sincal-updates.'
    }
}

function Invoke-PythonCompile([string]$ProjectRoot) {
    $pythonFiles = @(
        (Join-Path $ProjectRoot 'main.py'),
        (Join-Path $ProjectRoot 'tools\export_distribution.py'),
        (Join-Path $ProjectRoot 'tests\selfcheck_runtime.py')
    ) + @(Get-ChildItem (Join-Path $ProjectRoot 'sincal') -Recurse -Filter *.py | ForEach-Object FullName)

    & python -m py_compile @pythonFiles
    if ($LASTEXITCODE -ne 0) {
        throw 'Falló py_compile.'
    }
}

function Invoke-PowerShellParse([string]$ProjectRoot) {
    $errors = @()
    foreach ($folder in @('scripts', 'tools')) {
        Get-ChildItem (Join-Path $ProjectRoot $folder) -Filter *.ps1 -ErrorAction SilentlyContinue | ForEach-Object {
            $tokens = $null
            $parseErrors = $null
            [System.Management.Automation.Language.Parser]::ParseFile($_.FullName, [ref]$tokens, [ref]$parseErrors) | Out-Null
            if ($parseErrors) {
                $errors += $parseErrors
            }
        }
    }
    if ($errors.Count -gt 0) {
        $errors | ForEach-Object { Write-Error $_ }
        throw 'Falló el parseo de scripts PowerShell.'
    }
}

function Invoke-SelfCheck([string]$ProjectRoot) {
    Push-Location $ProjectRoot
    try {
        & python 'tests\selfcheck_runtime.py'
        if ($LASTEXITCODE -ne 0) {
            throw 'Falló selfcheck_runtime.py.'
        }
        & python -m pytest tests -q --tb=short
        if ($LASTEXITCODE -ne 0) {
            throw 'Fallaron las pruebas unitarias.'
        }
    }
    finally {
        Pop-Location
    }
}

function Invoke-AutoCAD2025PluginBuild([string]$ProjectRoot) {
    $project = Join-Path $ProjectRoot 'src\Sincal.AutoCAD2025\Sincal.AutoCAD2025.csproj'
    $buildOutput = Join-Path $ProjectRoot 'src\Sincal.AutoCAD2025\bin\Release\net8.0-windows\Sincal.AutoCAD2025.dll'
    $bundleDir = Join-Path $ProjectRoot 'cad-packages\Autodesk\SINCAL.bundle\Contents\AutoCAD2025'
    $bundleDll = Join-Path $bundleDir 'Sincal.AutoCAD2025.dll'
    $bundleManifest = Join-Path $ProjectRoot 'cad-packages\Autodesk\SINCAL.bundle\PackageContents.xml'

    if (-not (Test-Path $bundleManifest)) {
        throw "No existe el manifiesto del bundle: $bundleManifest"
    }

    & dotnet build $project -c Release -t:Rebuild "-p:AutoCAD2025Dir=$AutoCAD2025SdkDir"
    if ($LASTEXITCODE -ne 0) {
        throw 'Falló la compilación del plugin AutoCAD 2025.'
    }
    if (-not (Test-Path $buildOutput)) {
        throw "No se generó la DLL del plugin: $buildOutput"
    }

    New-Item -ItemType Directory -Force -Path $bundleDir | Out-Null
    Copy-Item $buildOutput $bundleDll -Force
    if (-not (Test-Path $bundleDll)) {
        throw "No se ensambló la DLL en el bundle: $bundleDll"
    }
}

function Invoke-DwgPropsBuild([string]$ProjectRoot) {
    $project = Join-Path $ProjectRoot 'src\Sincal.DwgProps\Sincal.DwgProps.csproj'
    foreach ($year in $dwgYears) {
        if (Test-ComponentReceipt $dwgComponents[$year]) { continue }
        $cadDirectory = if ($year -eq 2025) { $AutoCAD2025SdkDir } else { Join-Path $env:ProgramFiles "Autodesk\AutoCAD $year" }
        if (-not (Test-Path -LiteralPath (Join-Path $cadDirectory 'acdbmgd.dll'))) {
            throw "Falta el SDK instalado de AutoCAD $year para el conector DWGPROPS."
        }
        $framework = if ($year -le 2026) { 'net8.0-windows' } else { 'net10.0-windows' }
        $runtimeConfig = Join-Path $cadDirectory 'acdbmgd.runtimeconfig.json'
        if (Test-Path -LiteralPath $runtimeConfig) {
            $runtime = (Get-Content -LiteralPath $runtimeConfig -Raw | ConvertFrom-Json).runtimeOptions.tfm
            if ($runtime -notmatch '^net\d+\.0$') { throw "Runtime de AutoCAD $year no compatible: $runtime" }
            $framework = "$runtime-windows"
        }
        & dotnet build $project -c Release -t:Rebuild "-p:AutoCADDir=$cadDirectory" "-p:CadTargetFramework=$framework" -o (Join-Path $ProjectRoot "src\Sincal.DwgProps\bin\$year") --nologo
        if ($LASTEXITCODE -ne 0) { throw "No se pudo compilar DWGPROPS para AutoCAD $year." }
    }
}

function Get-SigningCertificate([string]$Subject, [string]$Thumbprint) {
    $certs = Get-ChildItem Cert:\CurrentUser\My |
        Where-Object {
            $_.HasPrivateKey -and
            $_.NotAfter -gt (Get-Date) -and
            (
                ($Thumbprint -and $_.Thumbprint -eq $Thumbprint) -or
                ((-not $Thumbprint) -and $_.Subject -match $Subject)
            )
        } |
        Sort-Object NotAfter -Descending

    if (-not $certs) {
        if ($Thumbprint) {
            throw "No se encontró un certificado válido con thumbprint '$Thumbprint'."
        }
        throw "No se encontró un certificado válido para '$Subject'."
    }

    return $certs | Select-Object -First 1
}

function Sign-File([string]$Path, $Certificate, [int]$MaxAttempts = 3) {
    $existing = Get-AuthenticodeSignature -FilePath $Path
    if ($existing.Status -eq 'Valid' -and $null -ne $existing.TimeStamperCertificate -and
        $existing.SignerCertificate.Thumbprint -eq $Certificate.Thumbprint) {
        return $existing
    }
    $lastError = $null

    for ($attempt = 1; $attempt -le $MaxAttempts; $attempt++) {
        Start-Sleep -Seconds 2
        try {
            $result = Set-AuthenticodeSignature -FilePath $Path -Certificate $Certificate -TimestampServer 'http://timestamp.digicert.com'
            $actual = Get-AuthenticodeSignature $Path

            Write-Host ("Intento de firma {0}/{1}: Result={2} / Actual={3} / Timestamp={4}" -f $attempt, $MaxAttempts, $result.Status, $actual.Status, ($null -ne $actual.TimeStamperCertificate)) -ForegroundColor DarkGray

            if (($actual.Status -eq 'Valid') -and ($null -ne $actual.TimeStamperCertificate)) {
                return $actual
            }

            $lastError = "Result=$($result.Status) Message=$($result.StatusMessage) Actual=$($actual.Status) Timestamp=$($null -ne $actual.TimeStamperCertificate)"
        }
        catch {
            $lastError = $_.Exception.Message
        }

        if ($attempt -lt $MaxAttempts) {
            Write-Host "Reintentando firma de '$Path'..." -ForegroundColor Yellow
            Start-Sleep -Seconds 3
        }
    }

    throw "La firma de '$Path' no quedó válida tras $MaxAttempts intentos. Detalle: $lastError"
}

function Resolve-InnoSetupPath([string]$Provided) {
    if ($Provided) {
        if (-not (Test-Path $Provided)) {
            throw "No existe ISCC en '$Provided'."
        }
        return $Provided
    }

    $candidates = @(
        'C:\Program Files (x86)\Inno Setup 6\ISCC.exe',
        'C:\Program Files\Inno Setup 6\ISCC.exe'
    )

    foreach ($candidate in $candidates) {
        if (Test-Path $candidate) {
            return $candidate
        }
    }

    throw 'No se encontró Inno Setup (ISCC.exe).'
}

function Remove-ArtifactIfExists([string]$Path) {
    $resolvedTarget = [IO.Path]::GetFullPath($Path)
    $resolvedRoot = [IO.Path]::GetFullPath((Get-ProjectRoot)).TrimEnd('\')
    if (-not $resolvedTarget.StartsWith($resolvedRoot + '\', [StringComparison]::OrdinalIgnoreCase)) {
        throw "Artefacto fuera del repositorio: $resolvedTarget"
    }
    if (-not (Test-Path $Path)) {
        return
    }

    for ($attempt = 1; $attempt -le 5; $attempt++) {
        try {
            Remove-Item -LiteralPath $resolvedTarget -Force -Recurse -ErrorAction Stop
            return
        }
        catch {
            if ($attempt -eq 5) {
                throw "No se pudo eliminar '$Path'. Asegúrate de que no esté en uso y vuelve a intentarlo. Detalle: $($_.Exception.Message)"
            }
            Start-Sleep -Seconds 2
        }
    }
}

function Assert-ArtifactExists([string]$Path) {
    if (-not (Test-Path $Path)) {
        throw "No se generó el artefacto esperado: $Path"
    }
}

function Assert-AppPayloadContents([string]$Path) {
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $archive = [System.IO.Compression.ZipFile]::OpenRead($Path)
    try {
        $entries = @($archive.Entries | ForEach-Object { $_.FullName.Replace('\', '/') })
        $required = @(
            'SINCAL.exe',
            'version.json',
            'tutoriales.json',
            'lisps/SINCAL.lsp',
            'startup/SINCAL_STARTUP.lsp',
            'scripts/AUDIT.ps1',
            'scripts/SINCAL_ENGINE.ps1',
            'plotstyles/SINCAL_A1 (2025).ctb',
            'masters/FORMATOS ANOTATIVOS ACAD_2025.dwg',
            'mapas/mapas_calibrados.json',
            'mapas/ayuda_travesano.png',
            'assets/icons/logo.ico',
            'assets/fonts/GT Pressura Regular.ttf',
            'assets/fonts/GTPressura-Bold.ttf',
            'assets/fonts/HelveticaNeueRoman.ttf',
            'assets/fonts/HelveticaNeueBold.ttf',
            'assets/fonts/roboto-400.ttf',
            'assets/fonts/roboto-700.ttf',
            'assets/fonts/roboto-condensed-700.ttf',
            'assets/fonts/roboto-flex-400.ttf',
            'assets/fonts/roboto-mono-400.ttf',
            'assets/fonts/roboto-mono-700.ttf'
        )
        $missing = @($required | Where-Object { $_ -notin $entries })
        if ($DesktopWeb -and 'SincalShell.dll' -notin $entries) {
            throw 'El paquete no contiene la extensión del Explorador.'
        }
        if ($DesktopWeb) {
            foreach ($year in $dwgYears) {
                if ("native/dwgprops/$year/Sincal.DwgProps.dll" -notin $entries) { throw "Falta el conector DWGPROPS $year." }
            }
        }
        foreach ($platform in @('AutoCAD', 'ZWCAD')) {
            if (-not ($entries -match "^native/revision-grip/Sincal\.RevisionGrip\.$platform\..+\.dll$")) {
                throw "Falta el editor de revisiones para $platform."
            }
        }
        if ($missing.Count -gt 0) {
            throw "El paquete de aplicación no contiene recursos esenciales: $($missing -join ', ')"
        }

        $regionalMaps = @($entries | Where-Object { $_ -match '^mapas/Region_.*\.png$' })
        if ($regionalMaps.Count -gt 0) {
            throw "El paquete de aplicación contiene mapas regionales que deben quedar bajo demanda: $($regionalMaps -join ', ')"
        }
        if (@($entries | Where-Object { $_ -match '(?i)(^|/)(pasarela_bim|pasarela-bim)(/|$)|SINCAL-Pasarela\.exe$' }).Count -gt 0) {
            throw 'Pasarela BIM debe distribuirse como módulo independiente, fuera del paquete principal.'
        }
        if (@($entries | Where-Object { $_ -match '(?i)(^|/)(ocr_runtime|prospecciones-ocr)(/|$)' }).Count -gt 0) {
            throw 'El OCR debe distribuirse mediante su instalador independiente.'
        }
    }
    finally {
        $archive.Dispose()
    }
}

function Write-Checksums([string]$OutputDirectory, [string[]]$Paths) {
    $outputPath = Join-Path $OutputDirectory 'SHA256SUMS.txt'
    $lines = foreach ($path in $Paths) {
        $hash = (Get-FileHash $path -Algorithm SHA256).Hash.ToLowerInvariant()
        "$hash *$([IO.Path]::GetFileName($path))"
    }
    Set-Content -Path $outputPath -Value $lines -Encoding UTF8
    return $outputPath
}

function New-ReleasePayloads(
    [string]$ProjectRoot,
    [string]$Version,
    [string]$DistExe,
    [string]$AppPayload,
    [string]$PluginPayload,
    [string]$StageRoot
) {
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $appStage = Join-Path $StageRoot 'app'
    $pluginStage = Join-Path $StageRoot 'plugin'
    New-Item -ItemType Directory -Force -Path $appStage, $pluginStage | Out-Null

    foreach ($relative in @('version.json', 'README.md', 'tutoriales.json')) {
        Copy-Item (Join-Path $ProjectRoot $relative) (Join-Path $appStage $relative) -Force
    }
    $iconStage = Join-Path $appStage 'assets\icons'
    New-Item -ItemType Directory -Force -Path $iconStage | Out-Null
    Copy-Item (Join-Path $ProjectRoot 'assets\icons\logo.ico') (Join-Path $iconStage 'logo.ico') -Force
    Copy-Item $DistExe (Join-Path $appStage 'SINCAL.exe') -Force
    if ($DesktopWeb) {
        Copy-Item (Join-Path $ProjectRoot 'shell_build\Release\SincalShell.dll') (Join-Path $appStage 'SincalShell.dll') -Force
        foreach ($year in $dwgYears) {
            $target = Join-Path $appStage "native\dwgprops\$year"
            New-Item -ItemType Directory -Path $target -Force | Out-Null
            Copy-Item (Join-Path $ProjectRoot "src\Sincal.DwgProps\bin\$year\Sincal.DwgProps.dll") $target
        }
    }
    $revisionBinaries = @(Get-ChildItem -LiteralPath (Join-Path $ProjectRoot 'src\Sincal.RevisionGrip\bin\distribution') -Filter 'Sincal.RevisionGrip.*.dll' -File)
    if (-not ($revisionBinaries.Name -match '\.AutoCAD\.')) { throw 'Falta el editor de revisiones para AutoCAD.' }
    if (-not ($revisionBinaries.Name -match '\.ZWCAD\.')) { throw 'Falta el editor de revisiones para ZWCAD.' }
    $revisionStage = Join-Path $appStage 'native\revision-grip'
    New-Item -ItemType Directory -Path $revisionStage -Force | Out-Null
    foreach ($binary in $revisionBinaries) { Copy-Item -LiteralPath $binary.FullName -Destination $revisionStage }
    $fontStage = Join-Path $appStage 'assets\fonts'
    New-Item -ItemType Directory -Force -Path $fontStage | Out-Null
    Get-ChildItem (Join-Path $ProjectRoot 'assets\fonts') -File | Where-Object {
        $_.Extension -in @('.ttf', '.otf', '.txt') -or $_.Name -eq 'README.md'
    } | ForEach-Object {
        Copy-Item $_.FullName (Join-Path $fontStage $_.Name) -Force
    }

    # La primera apertura debe ser funcional incluso antes de crear el estado de
    # sincronización. Se incluyen sólo los recursos esenciales y livianos; cada
    # mapa regional continúa descargándose bajo demanda desde el canal público.
    $coreResourcePolicies = @(
        [pscustomobject]@{ Directory = 'lisps'; Extensions = @('.lsp') },
        [pscustomobject]@{ Directory = 'startup'; Extensions = @('.lsp') },
        [pscustomobject]@{ Directory = 'scripts'; Extensions = @('.bat', '.ps1', '.scr') },
        [pscustomobject]@{ Directory = 'plotstyles'; Extensions = @('.ctb') },
        [pscustomobject]@{ Directory = 'masters'; Extensions = @('.dwg') }
    )
    foreach ($policy in $coreResourcePolicies) {
        $sourceDirectory = Join-Path $ProjectRoot $policy.Directory
        Get-ChildItem $sourceDirectory -Recurse -File | Where-Object {
            $_.Extension.ToLowerInvariant() -in $policy.Extensions
        } | ForEach-Object {
            $relative = [IO.Path]::GetRelativePath($ProjectRoot, $_.FullName)
            $destination = Join-Path $appStage $relative
            New-Item -ItemType Directory -Force -Path (Split-Path -Parent $destination) | Out-Null
            Copy-Item $_.FullName $destination -Force
        }
    }
    foreach ($relative in @('mapas\mapas_calibrados.json', 'mapas\ayuda_travesano.png')) {
        $destination = Join-Path $appStage $relative
        New-Item -ItemType Directory -Force -Path (Split-Path -Parent $destination) | Out-Null
        Copy-Item (Join-Path $ProjectRoot $relative) $destination -Force
    }

    $bundleSource = Join-Path $ProjectRoot 'cad-packages\Autodesk\SINCAL.bundle'
    Copy-Item (Join-Path $bundleSource '*') $pluginStage -Recurse -Force

    [System.IO.Compression.ZipFile]::CreateFromDirectory(
        $appStage,
        $AppPayload,
        [System.IO.Compression.CompressionLevel]::Optimal,
        $false
    )
    [System.IO.Compression.ZipFile]::CreateFromDirectory(
        $pluginStage,
        $PluginPayload,
        [System.IO.Compression.CompressionLevel]::Optimal,
        $false
    )

    return [pscustomobject]@{
        AppHash = (Get-FileHash $AppPayload -Algorithm SHA256).Hash.ToLowerInvariant()
        AppInstalledBytes = [int64](Get-ChildItem $appStage -Recurse -File | Measure-Object Length -Sum).Sum
        PluginHash = (Get-FileHash $PluginPayload -Algorithm SHA256).Hash.ToLowerInvariant()
        PluginInstalledBytes = [int64](Get-ChildItem $pluginStage -Recurse -File | Measure-Object Length -Sum).Sum
    }
}

function Write-ReleaseManifest(
    [string]$Path,
    [string]$Version,
    [string]$Installer,
    [string]$AppPayload,
    [string]$PluginPayload,
    [string]$AppUrl,
    [string]$PluginUrl,
    [object]$PasarelaModuleInfo
) {
    $manifest = [ordered]@{
        schema = 1
        product = 'SINCAL Suite'
        release = $Version
        assets = [ordered]@{
            installer = [ordered]@{
                name = [IO.Path]::GetFileName($Installer)
                bytes = (Get-Item $Installer).Length
                sha256 = (Get-FileHash $Installer -Algorithm SHA256).Hash.ToLowerInvariant()
            }
            application = [ordered]@{
                name = [IO.Path]::GetFileName($AppPayload)
                url = $AppUrl
                bytes = (Get-Item $AppPayload).Length
                sha256 = (Get-FileHash $AppPayload -Algorithm SHA256).Hash.ToLowerInvariant()
            }
            autocad_plugin = [ordered]@{
                name = [IO.Path]::GetFileName($PluginPayload)
                url = $PluginUrl
                bytes = (Get-Item $PluginPayload).Length
                sha256 = (Get-FileHash $PluginPayload -Algorithm SHA256).Hash.ToLowerInvariant()
            }
        }
    }
    if ($null -ne $PasarelaModuleInfo) {
        $manifest.assets.pasarela_bim = [ordered]@{
            name = [IO.Path]::GetFileName($PasarelaModuleInfo.zip)
            url = $PasarelaModuleInfo.url
            version = $PasarelaModuleInfo.version
            host_api = $PasarelaModuleInfo.host_api
            embedding = $PasarelaModuleInfo.embedding
            bytes = $PasarelaModuleInfo.bytes
            sha256 = $PasarelaModuleInfo.sha256
        }
        $manifest.assets.pasarela_installer = [ordered]@{
            name = [IO.Path]::GetFileName($PasarelaModuleInfo.installer)
            bytes = (Get-Item $PasarelaModuleInfo.installer).Length
            sha256 = (Get-FileHash $PasarelaModuleInfo.installer -Algorithm SHA256).Hash.ToLowerInvariant()
        }
    }
    $manifest | ConvertTo-Json -Depth 8 | Set-Content -Path $Path -Encoding UTF8
    return $Path
}

$projectRoot = Get-ProjectRoot
$version = Read-Version $projectRoot
$distExe = Join-Path $projectRoot 'dist\SINCAL.exe'
$pluginDll = Join-Path $projectRoot 'cad-packages\Autodesk\SINCAL.bundle\Contents\AutoCAD2025\Sincal.AutoCAD2025.dll'
$releaseOutputDir = Join-Path $projectRoot ("installer_output\{0}" -f $version)
$installerExe = Join-Path $releaseOutputDir ("Setup_SINCAL_{0}.exe" -f $version)
$appPayload = Join-Path $releaseOutputDir ("SINCAL_App_{0}.zip" -f $version)
$pluginPayload = Join-Path $releaseOutputDir ("SINCAL_AutoCAD_{0}.zip" -f $version)
$releaseManifest = Join-Path $releaseOutputDir ("release-manifest_{0}.json" -f $version)
$payloadStage = Join-Path $projectRoot 'payload_stage'
New-Item -ItemType Directory -Force -Path $releaseOutputDir | Out-Null

Write-Step "Validando versión"
Assert-VersionConsistency -ProjectRoot $projectRoot -Version $version

Write-Step "Validando código"
Invoke-PythonCompile -ProjectRoot $projectRoot
Invoke-PowerShellParse -ProjectRoot $projectRoot
Invoke-SelfCheck -ProjectRoot $projectRoot

Write-Step "Compilando plugin AutoCAD 2025"
if ($CleanBuild) { Remove-ArtifactIfExists (Join-Path $projectRoot 'build') }
$nativeContext = (& dotnet --info | Out-String)
if ($LASTEXITCODE -ne 0) { throw 'No se pudo identificar la herramienta .NET.' }
$pluginComponent = New-ComponentReceipt -Name 'autocad-2025' `
    -Inputs (@((Join-Path $projectRoot 'src\Sincal.AutoCAD2025')) + @(Get-CadSdkInputs 2025 -AutoCAD2025SdkDir $AutoCAD2025SdkDir)) `
    -Outputs @($pluginDll) -Context $nativeContext
$dwgYears = @(2025, 2027)
if (Test-Path -LiteralPath (Join-Path $env:ProgramFiles 'Autodesk\AutoCAD 2026\acdbmgd.dll')) {
    $dwgYears = @(2025, 2026, 2027)
}
$dwgComponents = @{}
foreach ($year in $dwgYears) {
    $dwgComponents[$year] = New-ComponentReceipt -Name "dwgprops-$year" `
        -Inputs (@((Join-Path $projectRoot 'src\Sincal.DwgProps')) + @(Get-CadSdkInputs $year -AutoCAD2025SdkDir $AutoCAD2025SdkDir)) `
        -Outputs @((Join-Path $projectRoot "src\Sincal.DwgProps\bin\$year\Sincal.DwgProps.dll")) -Context $nativeContext
}
if (-not (Test-ComponentReceipt $pluginComponent)) { Invoke-AutoCAD2025PluginBuild -ProjectRoot $projectRoot }
if ($DesktopWeb) { Invoke-DwgPropsBuild -ProjectRoot $projectRoot }
Write-Step 'Compilando editor de revisiones AutoCAD/ZWCAD'
& (Join-Path $projectRoot 'tools\build_revision_grip.ps1')
if ($LASTEXITCODE -ne 0) { throw 'Fallo la compilacion del editor de revisiones.' }
if ($DesktopWeb) {
    Write-Step 'Compilando integración del Explorador'
    $cmake = Get-Command cmake -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source -First 1
    if (-not $cmake) {
        $vswhere = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio\Installer\vswhere.exe'
        if (Test-Path $vswhere) {
            $cmake = & $vswhere -latest -products '*' -find 'Common7\IDE\CommonExtensions\Microsoft\CMake\CMake\bin\cmake.exe' | Select-Object -First 1
        }
    }
    if (-not $cmake) { throw 'Instala Visual C++ Build Tools con CMake antes de compilar.' }
    $shellInputs = @((Join-Path $projectRoot 'src\Sincal.Shell'), $cmake)
    $vswhere = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio\Installer\vswhere.exe'
    $shellContext = if (Test-Path $vswhere) { & $vswhere -latest -products '*' -format json | Out-String } else { $nativeContext }
    $shellComponent = New-ComponentReceipt -Name 'explorer-shell' -Inputs $shellInputs `
        -Outputs @((Join-Path $projectRoot 'shell_build\Release\SincalShell.dll')) -Context $shellContext
    if (-not (Test-ComponentReceipt $shellComponent)) {
    & $cmake -S (Join-Path $projectRoot 'src\Sincal.Shell') -B (Join-Path $projectRoot 'shell_build') -A x64
    if ($LASTEXITCODE -ne 0) { throw 'No se pudo configurar SincalShell: instala CMake y Visual C++ Build Tools.' }
    & $cmake --build (Join-Path $projectRoot 'shell_build') --config Release --clean-first
    if ($LASTEXITCODE -ne 0) { throw 'Falló SincalShell.' }
    & python (Join-Path $projectRoot 'tests\selfcheck_shell.py') (Join-Path $projectRoot 'shell_build\Release\SincalShell.dll')
    if ($LASTEXITCODE -ne 0) { throw 'Falló la comprobación COM aislada de SincalShell.' }
    }
}

Write-Step "Limpiando artefactos previos"
Remove-ArtifactIfExists $installerExe
Remove-ArtifactIfExists $appPayload
Remove-ArtifactIfExists $pluginPayload
Remove-ArtifactIfExists $releaseManifest
Remove-ArtifactIfExists $payloadStage
Remove-ArtifactIfExists (Join-Path $releaseOutputDir 'SHA256SUMS.txt')

Write-Step "Compilando ejecutable"
$pythonContext = & python (Join-Path $projectRoot 'tools\build_cache.py') environment
if ($LASTEXITCODE -ne 0) { throw 'No se pudo identificar el entorno de compilación Python.' }
$environmentFile = Join-Path $projectRoot 'build\python-environment.txt'
$pythonEnvironmentChanged = -not (Test-Path $environmentFile)
if (-not $pythonEnvironmentChanged) { $pythonEnvironmentChanged = (Get-Content $environmentFile -Raw).Trim() -ne $pythonContext.Trim() }
$appComponent = New-ComponentReceipt -Name 'desktop-web' `
    -Inputs @((Join-Path $projectRoot 'sincal'), (Join-Path $projectRoot 'desktop_main.py'),
        (Join-Path $projectRoot 'packaging\windows\SINCAL_Web.spec'),
        (Join-Path $projectRoot 'packaging\windows\SINCAL.manifest'),
        (Join-Path $projectRoot 'assets\fonts'), (Join-Path $projectRoot 'assets\icons'),
        (Join-Path $projectRoot 'requirements-build.txt'), (Join-Path $projectRoot 'requirements-desktop-web.txt')) `
    -Outputs @($distExe) -Context $pythonContext
if (-not (Test-ComponentReceipt $appComponent)) {
# An altered EXE must be regenerated even if its timestamp looks newer.
Remove-ArtifactIfExists $distExe
Push-Location $projectRoot
try {
    $applicationSpec = if ($DesktopWeb) { 'packaging\windows\SINCAL_Web.spec' } else { 'packaging\windows\SINCAL.spec' }
    $pyInstallerArguments = @('-m', 'PyInstaller', '--noconfirm')
    if ($CleanBuild -or $pythonEnvironmentChanged) { $pyInstallerArguments += '--clean' }
    & python @pyInstallerArguments $applicationSpec
    if ($LASTEXITCODE -ne 0) {
        throw 'PyInstaller terminó con error.'
    }
}
finally {
    Pop-Location
}
}
Assert-ArtifactExists $distExe

Write-Step 'Verificando que el ejecutable contiene la interfaz web'
& python (Join-Path $projectRoot 'tools\verify_desktop_payload.py') $distExe
if ($LASTEXITCODE -ne 0) { throw 'El ejecutable no corresponde al escritorio web de SINCAL.' }

$certificate = $null
if (-not $SkipSigning) {
    Write-Step "Buscando certificado de firma"
    $certificate = Get-SigningCertificate -Subject $CertificateSubject -Thumbprint $CertificateThumbprint
    Write-Host ("Certificado seleccionado: {0} | {1} | Expira: {2}" -f $certificate.Subject, $certificate.Thumbprint, $certificate.NotAfter) -ForegroundColor DarkCyan

    Write-Step "Firmando ejecutable"
    Sign-File -Path $distExe -Certificate $certificate

    Write-Step "Firmando plugin AutoCAD 2025"
    Sign-File -Path $pluginDll -Certificate $certificate
    Get-ChildItem -LiteralPath (Join-Path $projectRoot 'src\Sincal.RevisionGrip\bin\distribution') -Filter 'Sincal.RevisionGrip.*.dll' -File | ForEach-Object {
        Sign-File -Path $_.FullName -Certificate $certificate
    }
    if ($DesktopWeb) {
        Sign-File -Path (Join-Path $projectRoot 'shell_build\Release\SincalShell.dll') -Certificate $certificate
        foreach ($year in $dwgYears) {
            Sign-File -Path (Join-Path $projectRoot "src\Sincal.DwgProps\bin\$year\Sincal.DwgProps.dll") -Certificate $certificate
        }
    }
}
Save-ComponentReceipt $pluginComponent
Save-ComponentReceipt $appComponent
foreach ($component in $dwgComponents.Values) { Save-ComponentReceipt $component }
if ($DesktopWeb) { Save-ComponentReceipt $shellComponent }

Write-Step "Creando paquetes remotos"
$payloadInfo = New-ReleasePayloads `
    -ProjectRoot $projectRoot `
    -Version $version `
    -DistExe $distExe `
    -AppPayload $appPayload `
    -PluginPayload $pluginPayload `
    -StageRoot $payloadStage
Assert-AppPayloadContents -Path $appPayload
Remove-ArtifactIfExists $payloadStage
$releaseBaseUrl = "https://github.com/drossull/sincal-updates/releases/download/$version"
$appPayloadUrl = "$releaseBaseUrl/$([IO.Path]::GetFileName($appPayload))"
$pluginPayloadUrl = "$releaseBaseUrl/$([IO.Path]::GetFileName($pluginPayload))"

# Este build tiene su propia spec y su propio payload. Nunca se añade al EXE
# principal ni obliga a recompilar CAD/OCR cuando se distribuye por separado.
$pasarelaInfo = $null
if (-not $SkipPasarelaModule) {
    Write-Step 'Preparando módulo opcional Pasarela BIM'
    $moduleBuild = Join-Path $projectRoot 'tools\build_pasarela_module.py'
    $moduleDescriptor = Get-Content (Join-Path $projectRoot 'packaging\windows\pasarela-bim\module.json') -Raw | ConvertFrom-Json
    $moduleCacheDir = Join-Path $projectRoot "installer_output\pasarela-bim\v$($moduleDescriptor.version)"
    $moduleExecutable = Join-Path $projectRoot 'dist\pasarela-bim\SINCAL-Pasarela.exe'
    $moduleArchive = Join-Path $moduleCacheDir "SINCAL_Pasarela_v$($moduleDescriptor.version).zip"
    $moduleInstaller = Join-Path $moduleCacheDir "Setup_SINCAL_Pasarela_v$($moduleDescriptor.version).exe"
    $moduleReport = Join-Path $moduleCacheDir 'pasarela-module-build.json'
    $moduleIscc = Resolve-InnoSetupPath -Provided $InnoSetupPath
    $signingContext = if ($SkipSigning) { 'unsigned' } else { $certificate.Thumbprint }
    $moduleComponent = New-ComponentReceipt -Name 'pasarela-bim' `
        -Inputs @((Join-Path $projectRoot 'pasarela_bim'), $moduleBuild, $moduleIscc,
            (Join-Path $projectRoot 'packaging\windows\SINCAL_Pasarela.spec'),
            (Join-Path $projectRoot 'packaging\windows\SINCAL_Pasarela_Installer.iss'),
            (Join-Path $projectRoot 'packaging\windows\pasarela_entry.py'),
            (Join-Path $projectRoot 'packaging\windows\pasarela-bim\module.json'),
            (Join-Path $projectRoot 'assets\icons\logo.ico')) `
        -Outputs @($moduleExecutable, $moduleArchive, $moduleInstaller, $moduleReport) `
        -Context "$pythonContext | $signingContext"
    $reuseModule = Test-ComponentReceipt $moduleComponent
    if ($reuseModule -and -not $SkipSigning) {
        foreach ($signedFile in @($moduleExecutable, $moduleInstaller)) {
            $moduleSignature = Get-AuthenticodeSignature -FilePath $signedFile
            if ($moduleSignature.Status -ne 'Valid' -or $null -eq $moduleSignature.TimeStamperCertificate) { $reuseModule = $false }
        }
    }
    if (-not $reuseModule) {
    Remove-ArtifactIfExists $moduleExecutable
    $moduleBuildArguments = @('--output-dir', $moduleCacheDir, '--skip-installer')
    if ($CleanBuild -or $pythonEnvironmentChanged) { $moduleBuildArguments += '--clean' }
    $moduleJson = & python $moduleBuild @moduleBuildArguments
    if ($LASTEXITCODE -ne 0) { throw 'Falló la compilación del módulo Pasarela BIM.' }
    $pasarelaInfo = $moduleJson | ConvertFrom-Json
    if (-not $SkipSigning) {
        Sign-File -Path $pasarelaInfo.executable -Certificate $certificate
    }
    # Rehacer manifiesto y ZIP DESPUÉS de firmar: el hash cubre el binario final.
    $moduleJson = & python $moduleBuild --output-dir $moduleCacheDir --skip-build --iscc $moduleIscc --smoke-test
    if ($LASTEXITCODE -ne 0) { throw 'Falló el empaquetado/verificación del módulo Pasarela BIM.' }
    $pasarelaInfo = $moduleJson | ConvertFrom-Json
    if (-not $SkipSigning) {
        Sign-File -Path $pasarelaInfo.installer -Certificate $certificate
    }
    Save-ComponentReceipt $moduleComponent
    }
    $pasarelaInfo = Get-Content $moduleReport -Raw | ConvertFrom-Json
    foreach ($asset in @('zip', 'installer')) {
        $source = $pasarelaInfo.$asset
        $destination = Join-Path $releaseOutputDir ([IO.Path]::GetFileName($source))
        Copy-Item -LiteralPath $source -Destination $destination -Force
        $pasarelaInfo.$asset = $destination
    }
    $pasarelaInfo | Add-Member -NotePropertyName url -NotePropertyValue "$releaseBaseUrl/$([IO.Path]::GetFileName($pasarelaInfo.zip))"
}

Write-Step "Compilando instalador"
$iscc = Resolve-InnoSetupPath -Provided $InnoSetupPath
$normalizedVersion = $version.TrimStart('v', 'V')
Push-Location $projectRoot
try {
    $moduleDefines = @('/DIncludePasarelaModule=0')
    if ($null -ne $pasarelaInfo) {
        $moduleDefines = @('/DIncludePasarelaModule=1',
            "/DPasarelaPayloadUrl=$($pasarelaInfo.url)",
            "/DPasarelaPayloadHash=$($pasarelaInfo.sha256)",
            "/DPasarelaPayloadSize=$($pasarelaInfo.installed_bytes)")
    }
    & $iscc `
        @moduleDefines `
        "/DDesktopWebSetup=$([int][bool]$DesktopWeb)" `
        "/DAppVersion=$normalizedVersion" `
        "/DAppVersionTag=$version" `
        "/DReleaseOutputDir=$releaseOutputDir" `
        "/DAppPayloadUrl=$appPayloadUrl" `
        "/DAppPayloadHash=$($payloadInfo.AppHash)" `
        "/DAppPayloadSize=$($payloadInfo.AppInstalledBytes)" `
        "/DPluginPayloadUrl=$pluginPayloadUrl" `
        "/DPluginPayloadHash=$($payloadInfo.PluginHash)" `
        "/DPluginPayloadSize=$($payloadInfo.PluginInstalledBytes)" `
        'packaging\windows\SINCAL_Installer.iss'
    if ($LASTEXITCODE -ne 0) {
        throw 'ISCC terminó con error.'
    }
}
finally {
    Pop-Location
}
Assert-ArtifactExists $installerExe

if (-not $SkipSigning) {
    Write-Step "Firmando instalador"
    Sign-File -Path $installerExe -Certificate $certificate
}

Write-Step "Generando manifiesto de release"
Write-ReleaseManifest `
    -Path $releaseManifest `
    -Version $version `
    -Installer $installerExe `
    -AppPayload $appPayload `
    -PluginPayload $pluginPayload `
    -AppUrl $appPayloadUrl `
    -PluginUrl $pluginPayloadUrl `
    -PasarelaModuleInfo $pasarelaInfo | Out-Null

Write-Step "Generando checksums"
$releasePaths = @(
    $installerExe,
    $appPayload,
    $pluginPayload,
    $releaseManifest
)
if ($null -ne $pasarelaInfo) {
    $releasePaths += @($pasarelaInfo.zip, $pasarelaInfo.installer)
}
$checksumFile = Write-Checksums -OutputDirectory $releaseOutputDir -Paths $releasePaths
New-Item -ItemType Directory -Force -Path (Split-Path -Parent $environmentFile) | Out-Null
Set-Content -LiteralPath $environmentFile -Value $pythonContext -Encoding UTF8

Write-Step "Resumen"
Get-Item $distExe, $pluginDll, $installerExe, $appPayload, $pluginPayload, $releaseManifest, $checksumFile | Select-Object FullName,Length,LastWriteTime | Format-List
if (-not $SkipSigning) {
    Get-AuthenticodeSignature $distExe, $pluginDll, $installerExe | Select-Object Path,Status,StatusMessage,@{n='Subject';e={$_.SignerCertificate.Subject}},@{n='NotAfter';e={$_.SignerCertificate.NotAfter}},@{n='Timestamp';e={$_.TimeStamperCertificate.Subject}} | Format-List
}

Write-Host "`nRelease lista para publicar: $version" -ForegroundColor Green
