param(
  [string]$InstallRoot = (Join-Path $env:LOCALAPPDATA 'PPTWorkbench'),
  [string]$UserHome = $env:USERPROFILE,
  [string]$CodexProfile = $(if ($env:CODEX_HOME) { $env:CODEX_HOME } else { Join-Path $env:USERPROFILE '.codex' }),
  [string]$BrowserCache = '',
  [switch]$RuntimeOnly
)
$ErrorActionPreference = 'Stop'
$sourceRoot = $PSScriptRoot
$runtimeRoot = Join-Path ([IO.Path]::GetFullPath($InstallRoot)) '0.4.0-dev'
$InstallRoot = [IO.Path]::GetFullPath($InstallRoot)
$browserRoot = if ($BrowserCache) { [IO.Path]::GetFullPath($BrowserCache) } else { Join-Path $InstallRoot 'browsers' }
if (-not [Environment]::Is64BitOperatingSystem) { throw 'This package requires Windows x64.' }
& (Join-Path $sourceRoot 'tools/verify-creative.ps1') -RuntimeRoot $sourceRoot
New-Item -ItemType Directory -Path $runtimeRoot -Force | Out-Null
foreach ($name in @('src','tools','skills','docs','modules')) {
  $from = Join-Path $sourceRoot $name
  $to = Join-Path $runtimeRoot $name
  if ([IO.Path]::GetFullPath($from) -ne [IO.Path]::GetFullPath($to)) {
    New-Item -ItemType Directory -Path $to -Force | Out-Null
    Get-ChildItem -LiteralPath $from -Force | ForEach-Object {
      if ($name -eq 'modules' -and $_.Name -eq 'creative-toolkit') {
        # Only copy the reviewed files. Project cards and reports stay local.
        $manifest=Get-Content -LiteralPath (Join-Path $sourceRoot 'tools/creative-toolkit.manifest.json') -Raw -Encoding UTF8 | ConvertFrom-Json
        foreach ($entry in $manifest.files) {
          $dest=Join-Path $to ('creative-toolkit/'+$entry.path)
          New-Item -ItemType Directory -Path (Split-Path $dest) -Force | Out-Null
          Copy-Item -LiteralPath (Join-Path $_.FullName $entry.path) -Destination $dest -Force
        }
      } else { Copy-Item -LiteralPath $_.FullName -Destination $to -Recurse -Force }
    }
  }
}
foreach ($name in @('package.json','package-lock.json','PROVENANCE.json','README.md','验收说明.md')) {
  if ((Join-Path $sourceRoot $name) -ne (Join-Path $runtimeRoot $name)) { Copy-Item -LiteralPath (Join-Path $sourceRoot $name) -Destination (Join-Path $runtimeRoot $name) -Force }
}
Write-Host '[1/5] Selecting the validated Node runtime...'
$nodePath=& (Join-Path $runtimeRoot 'tools/ensure-node.ps1') -RuntimeRoot $runtimeRoot
$npmCli = Join-Path (Split-Path $nodePath) 'node_modules\npm\bin\npm-cli.js'
if (-not (Test-Path -LiteralPath $npmCli)) { throw 'npm runtime is missing beside node.exe. Install a complete Node.js 22.12+ distribution.' }
$previousPath = $env:PATH
$previousBrowsers = $env:PLAYWRIGHT_BROWSERS_PATH
try {
  $env:PATH = (Split-Path $nodePath) + ';' + $env:PATH
  $env:PLAYWRIGHT_BROWSERS_PATH = $browserRoot
  Push-Location $runtimeRoot
  try {
    Write-Host '[2/5] Installing locked dependencies...'
    & $nodePath $npmCli ci --omit=dev --no-fund
    if ($LASTEXITCODE -ne 0) { throw 'npm ci failed.' }
    Write-Host '[3/5] Installing Chromium...'
    $browserReportFile=Join-Path $runtimeRoot 'browser-install-state.json'
    & $nodePath (Join-Path $runtimeRoot 'tools/install-chromium.mjs') --runtime-root $runtimeRoot --cache $browserRoot --report $browserReportFile
    if ($LASTEXITCODE -ne 0) { throw 'Chromium installation failed or timed out. Codex must inspect browser-install-state.json and its log; incomplete/shared caches were retained.' }
    $browserState=Get-Content -LiteralPath $browserReportFile -Raw -Encoding UTF8 | ConvertFrom-Json
    $browserRoot=$browserState.browser_cache
    $env:PLAYWRIGHT_BROWSERS_PATH=$browserRoot
    Write-Host '[4/5] Checking native PPTX export and error detection...'
    & $nodePath (Join-Path $runtimeRoot 'tools\smoke.mjs')
    if ($LASTEXITCODE -ne 0) { throw 'PPT smoke test failed; Codex configuration was not changed.' }
    $request = @{runtimeRoot=$runtimeRoot;node=$nodePath;browsers=$browserRoot;userHome=[IO.Path]::GetFullPath($UserHome);codexHome=[IO.Path]::GetFullPath($CodexProfile)}
    $requestFile = Join-Path $runtimeRoot 'install-request.json'
    [IO.File]::WriteAllText($requestFile,($request | ConvertTo-Json),[Text.UTF8Encoding]::new($false))
    if (-not $RuntimeOnly) {
      Write-Host '[5/5] Registering user-level Codex tools and skill...'
      & $nodePath (Join-Path $runtimeRoot 'tools\configure.mjs') $requestFile
      if ($LASTEXITCODE -ne 0) { throw 'Codex registration failed.' }
      & $nodePath (Join-Path $runtimeRoot 'tools\verify-registration.mjs') $requestFile
      if ($LASTEXITCODE -ne 0) { throw 'Configuration was written, but fresh MCP sessions failed. See error above; backups are in ppt-workbench-backups.' }
    }
  } finally { Pop-Location }
} finally {
  $env:PATH = $previousPath
  if ($null -eq $previousBrowsers) { Remove-Item Env:PLAYWRIGHT_BROWSERS_PATH -ErrorAction SilentlyContinue } else { $env:PLAYWRIGHT_BROWSERS_PATH=$previousBrowsers }
}
$workflowStatus = 'not_requested'
if (-not $RuntimeOnly) {
  try {
    & (Join-Path $runtimeRoot 'tools/install-workflow.ps1') -RuntimeRoot $runtimeRoot -UserHome $UserHome
    $workflowStatus = 'installed_platform_validation_pending'
  }
  catch {
    $workflowStatus = 'installation_failed'
    $failure=@{state='technical_failed';exceptionType=$_.Exception.GetType().FullName;errorId=$_.FullyQualifiedErrorId;script=$_.InvocationInfo.ScriptName;line=$_.InvocationInfo.ScriptLineNumber;message=$_.Exception.Message}
    [IO.File]::WriteAllText((Join-Path $runtimeRoot 'workflow-install-error.json'), ($failure | ConvertTo-Json), [Text.UTF8Encoding]::new($false))
    Write-Warning 'Creator workflow installation failed. PPT tools are retained; full workflow is incomplete.'
  }
}
$browserStatus='not_verified'
if (Test-Path -LiteralPath (Join-Path $runtimeRoot 'browser-onboarding.json')) {
  $browserStatus=(Get-Content -LiteralPath (Join-Path $runtimeRoot 'browser-onboarding.json') -Raw -Encoding UTF8 | ConvertFrom-Json).state
}
$summary = @{ppt='installed'; creators=$workflowStatus; browser=$browserStatus; monet='fixed_test_baseline_received_production_integration_pending'; fullWorkflowReady=$false}
[IO.File]::WriteAllText((Join-Path $runtimeRoot 'workflow-install-result.json'), ($summary | ConvertTo-Json), [Text.UTF8Encoding]::new($false))
if ($workflowStatus -eq 'installation_failed') {
  Write-Host 'Partial installation. Codex must inspect workflow-install-result.json and workflow-install-error.json, then resume failed modules.'
  exit 2
}
if ($RuntimeOnly) { Write-Host 'Runtime installed. Codex configuration was not changed.' }
else { Write-Host 'PPT and creator sources installed. Full workflow acceptance is pending; see workflow-install-result.json.' }
