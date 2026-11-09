param([Parameter(Mandatory=$true)][string]$Archive,[Parameter(Mandatory=$true)][string]$Destination,[int]$TimeoutSeconds=180)
$ErrorActionPreference='Stop'
if ($TimeoutSeconds -lt 1 -or -not [IO.Path]::IsPathRooted($Destination)) {throw 'Invalid bounded extraction request.'}
if ((Get-ChildItem -LiteralPath $Destination -Force -ErrorAction SilentlyContinue | Select-Object -First 1)) {throw 'Existing extraction content retained; choose a fresh stage.'}
# This is our own extraction worker only, never an existing shared application.
$worker=Start-Job -ScriptBlock {param($inputArchive,$outputDirectory) Expand-Archive -LiteralPath $inputArchive -DestinationPath $outputDirectory -ErrorAction Stop} -ArgumentList $Archive,$Destination
try {
  $finished=Wait-Job -Job $worker -Timeout $TimeoutSeconds
  if (-not $finished) {Stop-Job -Job $worker;throw ('Extraction timed out; partial stage retained at '+$Destination)}
  Receive-Job -Job $worker -ErrorAction Stop | Out-Null
  if ($worker.State -ne 'Completed') {throw ('Extraction failed; partial stage retained at '+$Destination)}
} finally {Remove-Job -Job $worker -Force -ErrorAction SilentlyContinue}
