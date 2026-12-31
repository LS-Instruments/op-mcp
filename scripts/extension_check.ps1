<#
.SYNOPSIS
Checks op-mcp's extension in Claude Desktop on Windows, after a person
installed it (#634).

.DESCRIPTION
    powershell -ExecutionPolicy Bypass -File scripts\extension_check.ps1 -Version 2.3.0rc1 -Python 3.14

Copy the test token to the clipboard first. The script looks at files only: it
starts nothing, changes nothing and sends nothing. It checks that

- one op-mcp extension is installed, in that version;
- it runs on the supported Python, and has its uv.lock;
- op-mcp's log has no error since its last start, and shows no broken
  characters;
- the token is in none of Claude Desktop's logs. The token is never shown.

It prints a table for the results comment, without addresses or log lines, and
exits 1 when a check failed. Windows PowerShell 5.1 reads a script without a
byte order mark in the computer's own encoding, so this file is ASCII only.
#>
param(
    [Parameter(Mandatory = $true)][string]$Version,
    [Parameter(Mandatory = $true)][string]$Python,
    # The test token, for the tests of this script; else the clipboard's text.
    [string]$TokenFile = "",
    [string]$Logs = "$env:LOCALAPPDATA\Claude\Logs",
    [string[]]$Extensions = @("$env:APPDATA\Claude", "$env:LOCALAPPDATA\Claude")
)

$ErrorActionPreference = "Stop"
$script:rows = @()
$script:failed = $false

function Add-Result([string]$Check, $Passed, [string]$Detail) {
    if ($null -eq $Passed) { $mark = "note" }
    elseif ($Passed) { $mark = "pass" }
    else { $mark = "FAIL"; $script:failed = $true }
    $script:rows += "| $Check | $mark | $Detail |"
}

function Read-Shared([string]$Path) {
    # Claude Desktop holds its logs open for writing.
    $share = [IO.FileShare]"ReadWrite, Delete"
    $stream = New-Object IO.FileStream($Path, [IO.FileMode]::Open, [IO.FileAccess]::Read, $share)
    try { (New-Object IO.StreamReader($stream, [Text.Encoding]::UTF8)).ReadToEnd() }
    finally { $stream.Dispose() }
}

# --- the extension ---------------------------------------------------------------

$installed = @()
foreach ($folder in $Extensions) {
    if (-not (Test-Path -LiteralPath $folder)) { continue }
    foreach ($file in Get-ChildItem -LiteralPath $folder -Recurse -Filter "manifest.json" -File -ErrorAction SilentlyContinue) {
        if ($file.FullName -match "[\\/](\.venv|node_modules)[\\/]") { continue }
        try { $manifest = (Read-Shared $file.FullName) | ConvertFrom-Json } catch { continue }
        if ($manifest.name -eq "op-mcp") {
            $installed += New-Object PSObject -Property @{
                Folder = $file.DirectoryName; Version = [string]$manifest.version
            }
        }
    }
}
Add-Result "One op-mcp extension is installed" ($installed.Count -eq 1) "found $($installed.Count)"
foreach ($extension in $installed) {
    Add-Result "Its version" ($extension.Version -eq $Version) "$($extension.Version), expected $Version"
    $config = Join-Path $extension.Folder ".venv/pyvenv.cfg"
    $found = "none"
    if (Test-Path -LiteralPath $config) {
        if ((Read-Shared $config) -match "(?m)^version(?:_info)?\s*=\s*(\d+\.\d+\.\d+)") { $found = $Matches[1] }
    }
    Add-Result "Its Python" ($found.StartsWith("$Python.")) "$found, expected $Python"
    Add-Result "Its uv.lock" (Test-Path -LiteralPath (Join-Path $extension.Folder "uv.lock")) ""
}

# --- the logs --------------------------------------------------------------------

$files = @()
if (Test-Path -LiteralPath $Logs) {
    $files = @(Get-ChildItem -LiteralPath $Logs -Recurse -File)
}
$own = @($files | Where-Object { $_.Name -eq "mcp-server-op-mcp.log" })
Add-Result "op-mcp's log exists" ($own.Count -eq 1) ""
if ($own.Count -eq 1) {
    $text = Read-Shared $own[0].FullName
    $start = $text.LastIndexOf("Initializing server")
    if ($start -lt 0) { $start = 0 }
    $last = $text.Substring($start)
    $errors = [regex]::Matches($last, "(?m)^.*(\bERROR\b|\[error\]|Traceback).*$").Count
    Add-Result "No error since its last start" ($errors -eq 0) "$errors lines; read them in the log"
    # What a wrong encoding leaves: the replacement character, or an escape.
    $broken = [regex]::Matches($last, "\uFFFD|\\u[0-9a-fA-F]{4}|\\U[0-9a-fA-F]{8}").Count
    Add-Result "No broken characters since then" ($broken -eq 0) "$broken found"
}

$uv = "no line"
foreach ($file in $files) {
    $lines = [regex]::Matches((Read-Shared $file.FullName), "(?m)\[UV Discovery\].*$")
    if ($lines.Count -gt 0) {
        if ($lines[$lines.Count - 1].Value -match "not found") { $uv = "Desktop's own" }
        else { $uv = "the computer's own" }
    }
}
Add-Result "The uv Desktop used" $null $uv

if ($TokenFile) { $token = (Read-Shared $TokenFile).Trim() }
else { $token = ([string](Get-Clipboard | Select-Object -First 1)).Trim() }
if ($token.Length -lt 20) {
    Add-Result "The token is in no log" $false "not checked: copy the token to the clipboard first"
}
else {
    $leaks = @($files | Where-Object { (Read-Shared $_.FullName).Contains($token) })
    $names = ($leaks | ForEach-Object { $_.Name }) -join ", "
    if ($files.Count -eq 0) { Add-Result "The token is in no log" $false "no logs found" }
    else { Add-Result "The token is in no log" ($leaks.Count -eq 0) "$($files.Count) files searched. $names" }
}
$token = $null

"| Check | Result | Detail |"
"|---|---|---|"
$script:rows
if ($script:failed) { exit 1 }
