param([Parameter(Mandatory=$true)][string]$RuntimeRoot,[string]$CandidateNode='')
$ErrorActionPreference='Stop'
$lock=Get-Content -LiteralPath (Join-Path $PSScriptRoot 'bootstrap-lock.json') -Raw -Encoding UTF8 | ConvertFrom-Json
$candidate=$CandidateNode
if (-not $candidate) {$command=Get-Command node -ErrorAction SilentlyContinue;if ($command) {$candidate=$command.Source}}
if ($candidate -and (Test-Path -LiteralPath $candidate)) {
  $version=& $candidate --version
  $npm=Join-Path (Split-Path $candidate) 'node_modules/npm/bin/npm-cli.js'
  if ($LASTEXITCODE -eq 0 -and $version -eq ('v'+$lock.node.version) -and (Test-Path -LiteralPath $npm) -and (Get-FileHash -LiteralPath $candidate -Algorithm SHA256).Hash.ToLowerInvariant() -eq $lock.node.binary_sha256) {return $candidate}
}
# Do not change the user's global Node or PATH. Newer does not mean validated.
return (& (Join-Path $PSScriptRoot 'bootstrap-runtime.ps1') -RuntimeRoot $RuntimeRoot -Component node)
