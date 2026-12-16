[CmdletBinding(DefaultParameterSetName = 'Setup')]
param(
    [string] $Distribution = 'Ubuntu',
    [Parameter(ParameterSetName = 'Check')]
    [switch] $Check,
    [Parameter(ParameterSetName = 'SystemPython')]
    [switch] $SystemPython,
    [Parameter(ParameterSetName = 'Help')]
    [switch] $Help
)

$ErrorActionPreference = 'Stop'

if ($Help) {
    Write-Output 'Usage: .\scripts\setup.ps1 [-Distribution Ubuntu] [-SystemPython | -Check | -Help]'
    Write-Output 'Install or verify the locked foundation in an existing WSL2 distro.'
    exit 0
}

$wslPath = (Get-Command wsl.exe -CommandType Application | Select-Object -First 1).Path
$repoRoot = (Get-Item -LiteralPath (Join-Path $PSScriptRoot '..')).FullName
$setupArguments = @()
if ($Check) {
    $setupArguments += '--check'
}
if ($SystemPython) {
    $setupArguments += '--system-python'
}

& $wslPath --distribution $Distribution --cd $repoRoot --exec bash scripts/setup-wsl.sh @setupArguments
exit $LASTEXITCODE
