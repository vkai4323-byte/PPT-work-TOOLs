param([Parameter(Mandatory=$true)][string]$RuntimeRoot, [ValidateSet('node','python','officecli','webbridge')][string]$Component, [switch]$DownloadOnly)
$ErrorActionPreference='Stop'
if (-not [Environment]::Is64BitOperatingSystem -or $env:PROCESSOR_ARCHITECTURE -eq 'ARM64') { throw 'This bootstrap targets Windows x64.' }
$lock=Get-Content -LiteralPath (Join-Path $PSScriptRoot 'bootstrap-lock.json') -Raw -Encoding UTF8 | ConvertFrom-Json
$entry=$lock.$Component
$cache=Join-Path $RuntimeRoot 'bootstrap-cache'
New-Item -ItemType Directory -Path $cache -Force | Out-Null
$filename=[IO.Path]::GetFileName(([Uri]$entry.url).AbsolutePath)
$archive=Join-Path $cache $filename
if (-not (Test-Path -LiteralPath $archive)) {
  $temp=$archive+'.'+[Guid]::NewGuid().ToString('N')+'.partial'
  Invoke-WebRequest -Uri $entry.url -OutFile $temp -UseBasicParsing -TimeoutSec 180
  if ((Get-FileHash -LiteralPath $temp -Algorithm SHA256).Hash.ToLowerInvariant() -ne $entry.sha256) { throw 'Bootstrap download hash mismatch.' }
  Move-Item -LiteralPath $temp -Destination $archive
}
if ((Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash.ToLowerInvariant() -ne $entry.sha256) { throw 'Bootstrap cache hash mismatch.' }
if ($DownloadOnly) { return $archive }
$directory=Join-Path $RuntimeRoot ('managed-tools/'+$Component+'-'+$entry.version)
$exeName=if($Component -eq 'node') {'node-v'+$entry.version+'-win-x64/node.exe'} elseif($Component -eq 'python') {'python.exe'} elseif($Component -eq 'webbridge') {'kimi-webbridge.exe'} else {'officecli.exe'}
$exe=Join-Path $directory $exeName
if (-not (Test-Path -LiteralPath $exe)) {
  if (Test-Path -LiteralPath $directory) { throw 'Incomplete runtime directory retained; inspect before retry.' }
  $stage=$directory+'.stage-'+[Guid]::NewGuid().ToString('N')
  New-Item -ItemType Directory -Path $stage -Force | Out-Null
  if ($Component -in @('node','python')) { & (Join-Path $PSScriptRoot 'expand-archive-bounded.ps1') -Archive $archive -Destination $stage }
  else { Copy-Item -LiteralPath $archive -Destination (Join-Path $stage $exeName) }
  $runtimePrefix=[IO.Path]::GetFullPath($RuntimeRoot).TrimEnd('\','/')+[IO.Path]::DirectorySeparatorChar
  foreach ($targetPath in @($stage,$directory)) {if (-not [IO.Path]::GetFullPath($targetPath).StartsWith($runtimePrefix,[StringComparison]::OrdinalIgnoreCase)) {throw 'Runtime extraction target outside the requested root.'}}
  Move-Item -LiteralPath $stage -Destination $directory
}
if ($Component -eq 'webbridge') {
  $help=& $exe --help
  if ($LASTEXITCODE -ne 0 -or ($help -join "`n") -notmatch 'kimi-webbridge') { throw 'WebBridge executable check failed.' }
} elseif ($Component -in @('node','python')) {
  $version=& $exe --version
  if ($LASTEXITCODE -ne 0 -or $version -notmatch [regex]::Escape($entry.version)) { throw 'Managed executable version check failed.' }
}
if ($Component -notin @('node','python') -and (Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash.ToLowerInvariant() -ne $entry.sha256) { throw 'Managed binary hash mismatch.' }
if ($Component -eq 'node' -and (Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash.ToLowerInvariant() -ne $entry.binary_sha256) {throw 'Managed Node binary hash mismatch.'}
return $exe
