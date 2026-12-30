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
$out = Join-Path $root ('local/' + (Get-Date -Format 'yyyyMMdd-HHmmss-fff') + '-p0-storage')
$raw = Join-Path $out 'raw'
New-Item -ItemType Directory -Path $raw -Force | Out-Null

# Read-only allowlist: every command below only reads sysfs, /proc, GPT sectors or metadata.
# No root escalation, no writes, no reboot, no push, no flash, no arbitrary user input.
$luns = @('sda','sdb','sdc','sdd','sde','sdf')
$lunList = $luns -join ' '
$queries = [ordered]@{
    identity  = 'getprop ro.product.model; getprop ro.product.device; getprop ro.board.platform; getprop ro.lineage.version; getprop ro.build.version.release; getprop ro.build.version.sdk; uname -a'
    boot      = 'getprop ro.boot.verifiedbootstate; getprop ro.boot.vbmeta.device_state; getprop ro.boot.flash.locked; getprop ro.boot.slot_suffix; getprop ro.build.ab_update; getprop ro.boot.dynamic_partitions; getprop ro.boot.bootdevice'
    partitions= 'cat /proc/partitions'
    byname    = 'ls -l /dev/block/by-name'
    geometry  = 'for d in ' + $lunList + '; do echo "@@ $d"; for f in size queue/logical_block_size queue/physical_block_size queue/optimal_io_size queue/minimum_io_size queue/alignment_offset queue/rotational; do printf "%s=" "$f"; cat /sys/block/$d/$f 2>/dev/null || echo NA; done; done'
    lbas      = 'for d in /sys/class/block/sd*; do n=${d##*/}; z=$(cat $d/size 2>/dev/null); s=$(cat $d/start 2>/dev/null); echo "$n $s $z"; done'
    gptprint  = 'for d in ' + $lunList + '; do echo "@@ $d"; sgdisk --print /dev/block/$d 2>&1; echo "@@ rc=$?"; done'
    supermeta = 'lpdump /dev/block/by-name/super 2>&1'
    blkid     = 'blkid 2>&1'
    usage     = 'df -k /data 2>&1; df -k / 2>&1; df -k /cache 2>&1'
}
$manifest = @()
foreach ($entry in $queries.GetEnumerator()) {
    $content = @(& $adbPath -s $Serial shell $entry.Value 2>&1)
    $status = $LASTEXITCODE
    $path = Join-Path $out ($entry.Key + '.txt')
    $content | Set-Content -LiteralPath $path -Encoding UTF8
    $manifest += [pscustomobject]@{ name=$entry.Key; command=$entry.Value; exitCode=$status; sha256=(Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash }
}

# Raw GPT sector dumps: LBA 0..33 (protective MBR, primary header, primary entries)
# and the last 34 sectors (backup entries + backup header). The bytes are carried as base64
# so the Windows adb text-mode stream cannot corrupt binary data; decoding happens locally.
function Save-Sectors([string]$Dev, [string]$Name, [string]$DdArgs, [int64]$Expected) {
    $b64 = (@(& $adbPath -s $Serial exec-out ('dd if=/dev/block/' + $Dev + ' ' + $DdArgs + ' 2>/dev/null | base64')) -join '')
    $text = $b64 -replace '\s', ''
    if (!$text) { throw ('Empty sector dump: ' + $Name) }
    $bytes = [Convert]::FromBase64String($text)
    if ($bytes.Length -ne $Expected) { throw ('Sector dump size mismatch for ' + $Name + ': ' + $bytes.Length + ' != ' + $Expected) }
    $bin = Join-Path $raw ($Name + '.bin')
    [IO.File]::WriteAllBytes($bin, $bytes)
    return [pscustomobject]@{ name=(Split-Path $bin -Leaf); bytes=$bytes.Length; sha256=(Get-FileHash -LiteralPath $bin -Algorithm SHA256).Hash; dd=('dd if=/dev/block/' + $Dev + ' ' + $DdArgs) }
}
$dumps = @()
$sizes = @{}
foreach ($lun in $luns) {
    $sectors = (& $adbPath -s $Serial shell ('cat /sys/block/' + $lun + '/size') | Out-String).Trim()
    if ($sectors -notmatch '^\d+$') { throw ('Cannot read sector count for ' + $lun) }
    $sizes[$lun] = [int64]$sectors
    # GPT LBA is 4096 bytes here; the kernel reports /sys 'size' in 512-byte units.
    $lba = [int64]$sectors / 8
    $dumps += Save-Sectors $lun ($lun + '-head') 'bs=4096 count=34' (34 * 4096)
    $dumps += Save-Sectors $lun ($lun + '-tail') ('bs=4096 skip=' + ($lba - 34) + ' count=34') (34 * 4096)
}

[pscustomobject]@{
    collectedAtUtc = (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')
    serial = $Serial
    lunSectors = $sizes
    queries = $manifest
    dumps = $dumps
} | ConvertTo-Json -Depth 6 | Set-Content -LiteralPath (Join-Path $out 'manifest.json') -Encoding UTF8
Write-Output "Read-only storage evidence: $out"
if (@($manifest | Where-Object exitCode -ne 0).Count) { throw 'Some queries failed; inspect manifest and evidence.' }
