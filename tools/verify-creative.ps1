param([Parameter(Mandatory=$true)][string]$RuntimeRoot)
$ErrorActionPreference='Stop'
$root=Join-Path $RuntimeRoot 'modules/creative-toolkit'
$manifest=Get-Content -LiteralPath (Join-Path $PSScriptRoot 'creative-toolkit.manifest.json') -Raw -Encoding UTF8 | ConvertFrom-Json
if ($manifest.schema -ne 1 -or -not ($manifest.files.path -contains 'ENTRY.md')) { throw 'Invalid creative toolkit manifest.' }
foreach ($entry in $manifest.files) {
  if ($entry.path -notmatch '^[A-Za-z0-9_-]+(/[A-Za-z0-9_-]+)*\.[a-z]+$') { throw 'Invalid creative toolkit path.' }
  $file=Join-Path $root $entry.path
  if (-not (Test-Path -LiteralPath $file -PathType Leaf) -or (Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash -ne $entry.sha256) {
    throw ('Creative toolkit missing or modified: '+$entry.path)
  }
}
Write-Host ('Creative toolkit verified: '+$manifest.files.Count+' files.')
