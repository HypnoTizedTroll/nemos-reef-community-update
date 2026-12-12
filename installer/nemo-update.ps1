# Nemo's Reef Community Update - installer and uninstaller (Windows PowerShell 5.1, nothing else needed).
# Started by "Install Update.cmd" or "Uninstall Update.cmd". It never starts the game and never deletes a save.
param([Parameter(Mandatory = $true)][ValidateSet('install', 'uninstall')][string]$Action)

$ErrorActionPreference = 'Stop'
$UpdateVersion = '1.1.1'
$BaseVersion = 'v0.1.0-beta.1'
$BaseExeSha = 'a3797e3c6d5c0523c1ed9a61909aba373c6c9fd548017c5325ae85120a09e675'
$ManifestName = 'community-update-manifest.json'
$Here = Split-Path -Parent $PSScriptRoot
$FilesRoot = Join-Path $Here 'files'
$SaveFolder = Join-Path $env:LOCALAPPDATA 'NemosReef\work\play'
$BackupRoot = Join-Path $env:LOCALAPPDATA 'NemosReef\backups'

function Say([string]$Text) { Write-Host $Text }
function Stop-Here([string]$Text) {
    Write-Host ''
    Write-Host "  STOPPED: $Text" -ForegroundColor Yellow
    exit 1
}
function Get-Sha([string]$Path) { (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLower() }
function Test-GameFolder([string]$Folder) {
    return ($Folder -and (Test-Path -LiteralPath (Join-Path $Folder 'NemosReef.exe') -PathType Leaf) -and
            (Test-Path -LiteralPath (Join-Path $Folder '_internal') -PathType Container))
}

function Find-Game {
    $parent = Split-Path -Parent $Here
    foreach ($candidate in @($parent, (Split-Path -Parent $parent))) {
        if (Test-GameFolder $candidate) { return (Resolve-Path -LiteralPath $candidate).Path }
    }
    Say ''
    Say '  I could not find the game next to this folder.'
    Say '  A window opens now: pick the Nemo''s Reef folder (the one with NemosReef.exe in it).'
    try {
        Add-Type -AssemblyName System.Windows.Forms
        $dialog = New-Object System.Windows.Forms.FolderBrowserDialog
        $dialog.Description = 'Pick the Nemo''s Reef game folder (the folder with NemosReef.exe in it)'
        if ($dialog.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK -and (Test-GameFolder $dialog.SelectedPath)) {
            return $dialog.SelectedPath
        }
    } catch { }
    $typed = Read-Host '  Or paste the game folder path here and press Enter'
    $typed = $typed.Trim('"', ' ')
    if (Test-GameFolder $typed) { return (Resolve-Path -LiteralPath $typed).Path }
    Stop-Here 'that is not the game folder (no NemosReef.exe in it). Nothing was changed.'
}

function Assert-Closed {
    if (Get-Process -Name 'NemosReef' -ErrorAction SilentlyContinue) {
        Stop-Here 'Nemo''s Reef is running. Close the game, then run this again. Nothing was changed.'
    }
}

function Remove-Bytecode([string]$PyFile) {
    $cache = Join-Path (Split-Path -Parent $PyFile) '__pycache__'
    if (-not (Test-Path -LiteralPath $cache)) { return }
    $stem = [System.IO.Path]::GetFileNameWithoutExtension($PyFile)
    Get-ChildItem -LiteralPath $cache -Filter "$stem.*.pyc" -ErrorAction SilentlyContinue | Remove-Item -Force
    if (-not (Get-ChildItem -LiteralPath $cache -Force)) { Remove-Item -LiteralPath $cache -Force }
}

function Read-Manifest([string]$Game) {
    $path = Join-Path $Game $ManifestName
    if (-not (Test-Path -LiteralPath $path)) { return $null }
    return (Get-Content -LiteralPath $path -Raw | ConvertFrom-Json)
}

function Undo-Install([string]$Game, $Manifest) {
    $left = @()
    foreach ($entry in $Manifest.files) {
        $dest = Join-Path $Game $entry.dest
        if ((Test-Path -LiteralPath $dest) -and ((Get-Sha $dest) -ne $entry.sha256)) {
            $left += "$($entry.dest) (changed after the install, left alone)"
            continue
        }
        if ($entry.original_backup) {
            if ((Test-Path -LiteralPath $entry.original_backup) -and ((Get-Sha $entry.original_backup) -eq $entry.original_sha256)) {
                Copy-Item -LiteralPath $entry.original_backup -Destination $dest -Force
                Say "  put back the original $($entry.dest)"
            } else {
                $left += "$($entry.dest) (its original copy is missing from the backup)"
                continue
            }
        } elseif (Test-Path -LiteralPath $dest) {
            Remove-Item -LiteralPath $dest -Force
            Say "  removed $($entry.dest)"
        }
        if ($dest.EndsWith('.py')) { Remove-Bytecode $dest }
    }
    foreach ($folder in @($Manifest.created_dirs | Sort-Object { $_.Length } -Descending)) {
        $full = Join-Path $Game $folder
        if ((Test-Path -LiteralPath $full) -and -not (Get-ChildItem -LiteralPath $full -Force)) {
            Remove-Item -LiteralPath $full -Force
        }
    }
    Remove-Item -LiteralPath (Join-Path $Game $ManifestName) -Force
    return $left
}

function Install-Update {
    Say ''
    Say "  Nemo's Reef Community Update $UpdateVersion - install"
    Say '  ----------------------------------------------'
    if (-not (Test-Path -LiteralPath (Join-Path $Here 'files.sha256'))) {
        Stop-Here 'the update folder is incomplete. Extract the whole zip first (right-click it, Extract All), then run Install Update.cmd from the extracted folder.'
    }
    $game = Find-Game
    Say "  Game folder: $game"
    Assert-Closed

    $info = Join-Path $game 'release-info.json'
    $version = ''
    if (Test-Path -LiteralPath $info) { $version = (Get-Content -LiteralPath $info -Raw | ConvertFrom-Json).version }
    if ($version -ne $BaseVersion -or (Get-Sha (Join-Path $game 'NemosReef.exe')) -ne $BaseExeSha) {
        Stop-Here "this update is made for the Revival Windows beta $BaseVersion, and your game is a different version ($version). Check our Discord for a matching update. Nothing was changed."
    }
    if (Test-Path -LiteralPath (Join-Path $game 'local-fixes-manifest.json')) {
        Stop-Here 'this game folder has a developer copy of the update. Remove it with its own tool first. Nothing was changed.'
    }

    $list = @()
    foreach ($line in (Get-Content -LiteralPath (Join-Path $Here 'files.sha256'))) {
        if (-not $line.Trim()) { continue }
        $sha, $rel = $line -split '  ', 2
        $source = Join-Path $FilesRoot $rel
        if (-not (Test-Path -LiteralPath $source) -or (Get-Sha $source) -ne $sha) {
            Stop-Here "the file $rel in the update folder is missing or damaged. Download the zip again. Nothing was changed."
        }
        $list += [pscustomobject]@{ sha = $sha; rel = $rel; source = $source }
    }

    $old = Read-Manifest $game
    if ($old) {
        Say "  Version $($old.version) is installed. Replacing it with $UpdateVersion."
        $left = Undo-Install $game $old
        if ($left.Count) { Stop-Here ("the old version could not be removed cleanly: " + ($left -join '; ')) }
    }

    $stamp = Get-Date -Format 'yyyy-MM-dd_HH-mm-ss'
    $backup = Join-Path $BackupRoot "${stamp}_before-community-update"
    New-Item -ItemType Directory -Path $backup -Force | Out-Null
    if (Test-Path -LiteralPath $SaveFolder) {
        Copy-Item -LiteralPath $SaveFolder -Destination (Join-Path $backup 'saves') -Recurse -Force
        $a = @(Get-ChildItem -LiteralPath $SaveFolder -Recurse -File -Force).Count
        $b = @(Get-ChildItem -LiteralPath (Join-Path $backup 'saves') -Recurse -File -Force).Count
        if ($a -ne $b) { Stop-Here "the save backup is incomplete ($b of $a files). Nothing in the game folder was changed." }
        Say "  Your reef is backed up in: $backup\saves"
    } else {
        Say '  No saved reef yet, so there is nothing to back up.'
    }

    $created = @()
    foreach ($folder in @('_internal\.deps', 'server')) {
        if (-not (Test-Path -LiteralPath (Join-Path $game $folder))) { $created += $folder }
    }
    $entries = @()
    $done = @()
    try {
        foreach ($item in $list) {
            $dest = Join-Path $game $item.rel
            $entry = [ordered]@{ dest = $item.rel; sha256 = $item.sha; original_backup = $null; original_sha256 = $null }
            if (Test-Path -LiteralPath $dest) {
                $kept = Join-Path $backup ('game\' + $item.rel)
                New-Item -ItemType Directory -Path (Split-Path -Parent $kept) -Force | Out-Null
                Copy-Item -LiteralPath $dest -Destination $kept -Force
                $entry.original_backup = $kept
                $entry.original_sha256 = Get-Sha $kept
            }
            New-Item -ItemType Directory -Path (Split-Path -Parent $dest) -Force | Out-Null
            $temp = "$dest.installing"
            Copy-Item -LiteralPath $item.source -Destination $temp -Force
            if ((Get-Sha $temp) -ne $item.sha) { throw "the copy of $($item.rel) did not match" }
            Move-Item -LiteralPath $temp -Destination $dest -Force
            Unblock-File -LiteralPath $dest -ErrorAction SilentlyContinue
            if ($dest.EndsWith('.py')) { Remove-Bytecode $dest }
            $done += [pscustomobject]$entry
            $entries += [pscustomobject]$entry
        }
    } catch {
        Say "  The install failed part-way: $($_.Exception.Message)"
        foreach ($entry in $done) {
            $dest = Join-Path $game $entry.dest
            if ($entry.original_backup) { Copy-Item -LiteralPath $entry.original_backup -Destination $dest -Force }
            elseif (Test-Path -LiteralPath $dest) { Remove-Item -LiteralPath $dest -Force }
        }
        Stop-Here 'everything this run copied was taken out again. Your game is as it was.'
    }
    $manifest = [ordered]@{
        version = $UpdateVersion; installed_at = (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'); backup = $backup
        files = $entries; created_dirs = $created
    }
    $manifest | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath (Join-Path $game $ManifestName) -Encoding UTF8
    Say ''
    Say "  DONE. $($entries.Count) files installed and checked."
    Say '  Start the game as you always do. The update runs by itself.'
    Say '  In the game, press F8 (or the cogwheel button) for the new Settings panel.'
    Say '  If the game will not start: double-click "Update Menu.cmd" in the game folder and press 3 (safety start).'
}

function Uninstall-Update {
    Say ''
    Say "  Nemo's Reef Community Update - uninstall"
    Say '  ----------------------------------------'
    $game = Find-Game
    Say "  Game folder: $game"
    Assert-Closed
    $manifest = Read-Manifest $game
    if (-not $manifest) { Stop-Here 'the update is not installed in this game folder. Nothing was changed.' }
    Say ''
    Say '  WARNING: a reef that owns one of the update''s new items (new Nursery items, rare plants, the free'
    Say '  shop packs) may not load without the update. Your reef from before the update is kept here:'
    Say "  $($manifest.backup)\saves"
    $answer = Read-Host '  Remove the update? Type Y and press Enter'
    if ($answer.Trim().ToUpper() -ne 'Y') { Stop-Here 'you did not type Y. Nothing was changed.' }
    $left = Undo-Install $game $manifest
    Say ''
    if ($left.Count) {
        Say '  Removed, but these were left in place:'
        foreach ($item in $left) { Say "    $item" }
    } else {
        Say '  DONE. The update is removed and the game is back to the original Revival.'
    }
    Say '  To get your old reef back: close the game, then copy the "saves" folder from the backup above'
    Say "  over $SaveFolder"
}

try {
    if ($Action -eq 'install') { Install-Update } else { Uninstall-Update }
} catch {
    Stop-Here ("something went wrong: " + $_.Exception.Message)
}
