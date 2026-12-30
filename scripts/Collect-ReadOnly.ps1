param(
    [string]$Serial,
    [string]$Adb = 'adb'
)
$ErrorActionPreference = 'Stop'
$adbCommand = Get-Command $Adb -ErrorAction Stop
$adbPath = $adbCommand.Source
$devices = @(& $adbPath devices)
if ($LASTEXITCODE -ne 0) { throw 'ADB device enumeration failed.' }
$online = @($devices | ForEach-Object {
    if ($_ -match '^(\S+)\s+device$') { $Matches[1] }
})
if (!$Serial) {
    if ($online.Count -ne 1) { throw 'Specify -Serial with exactly one authorized online target.' }
    $Serial = $online[0]
}
if ($Serial -notin $online) { throw 'Target is not authorized and online.' }
$device = (& $adbPath -s $Serial shell getprop ro.product.device | Out-String).Trim()
if ($LASTEXITCODE -ne 0 -or $device -notin @('apollo','apollon')) {
    throw 'Target is not an apollo/apollon device.'
}
$root = Split-Path $PSScriptRoot -Parent
$out = Join-Path $root ('local/' + (Get-Date -Format 'yyyyMMdd-HHmmss-fff'))
New-Item -ItemType Directory -Path $out -Force | Out-Null
# Explicit allowlist: no root, reboot, push, writes, or arbitrary user shell input.
$queries = [ordered]@{
    identity = 'getprop ro.product.model; getprop ro.product.device; getprop ro.board.platform; getprop ro.lineage.version; getprop ro.build.version.release; uname -a'
    boot = 'getprop ro.boot.verifiedbootstate; getprop ro.boot.vbmeta.device_state; getprop ro.boot.flash.locked; getprop ro.boot.slot_suffix; getprop ro.build.ab_update; getprop ro.virtual_ab.enabled; getprop ro.boot.dynamic_partitions'
    partitions = 'cat /proc/partitions; ls -l /dev/block/by-name'
    storage = 'df -k /data; cat /vendor/etc/fstab.qcom'
}
$manifest = @()
foreach ($entry in $queries.GetEnumerator()) {
    $content = @(& $adbPath -s $Serial shell $entry.Value 2>&1)
    $status = $LASTEXITCODE
    $path = Join-Path $out ($entry.Key + '.txt')
    $content | Set-Content -LiteralPath $path -Encoding UTF8
    $manifest += [pscustomobject]@{ name=$entry.Key; command=$entry.Value; exitCode=$status; sha256=(Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash }
}
$manifest | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath (Join-Path $out 'manifest.json') -Encoding UTF8
Write-Output "Local-only evidence: $out"
if (@($manifest | Where-Object exitCode -ne 0).Count) { throw 'Some queries failed; inspect manifest and evidence.' }
