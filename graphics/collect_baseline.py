"""Read-only collection of fixed graphics metadata and local-only GPU firmware."""
import argparse
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
import subprocess

ROOT=Path(__file__).resolve().parents[1]
FIRMWARE=('a650_gmu.bin','a650_sqe.fw','a650_zap.b00','a650_zap.b01','a650_zap.b02','a650_zap.elf','a650_zap.mdt')
QUERIES={
    'identity':'getprop ro.product.device; getprop ro.lineage.version; getprop sys.boot_completed',
    'nodes':'ls -l /dev/dri /dev/kgsl-3d0 /dev/graphics/fb0',
    'gpu_model':'cat /sys/class/kgsl/kgsl-3d0/gpu_model',
    'display_status':'cat /sys/class/drm/card0-DSI-1/status',
    'display_modes':'cat /sys/class/drm/card0-DSI-1/modes',
    'display_driver':'cat /sys/class/drm/card0/device/uevent',
    'gpu_driver':'cat /sys/class/kgsl/kgsl-3d0/device/uevent',
    'panel':'cat /sys/class/drm/card0-DSI-1/panel_info',
    'firmware_search_path':'cat /sys/module/firmware_class/parameters/path',
    'device_numbers':'cat /sys/class/drm/card0/dev; cat /sys/class/drm/renderD128/dev; cat /sys/class/kgsl/kgsl-3d0/dev',
}


def collect(serial):
    def call(command,binary=False):
        result=subprocess.run(['adb','-s',serial,'exec-out' if binary else 'shell',command],
            capture_output=True,timeout=30)
        if binary:
            if result.returncode: raise ValueError('Read failed: '+command)
            return result.stdout
        return dict(exit_code=result.returncode,stdout=result.stdout.decode('utf-8','replace').strip(),
                    stderr=result.stderr.decode('utf-8','replace').strip())
    if 'uid=0' not in call('id')['stdout']: raise ValueError('Existing root ADB required for read-only firmware capture')
    if call('getprop ro.product.device')['stdout']!='apollo': raise ValueError('Unexpected device')
    out=ROOT/'artifacts/graphics-review';out.mkdir(parents=True,exist_ok=True)
    firmware=out/'firmware';firmware.mkdir(exist_ok=True)
    report=dict(captured_utc=datetime.now(timezone.utc).isoformat(),queries={k:call(v) for k,v in QUERIES.items()},firmware=[])
    cmdline=call('cat /proc/cmdline')['stdout']
    report['display_boot_arguments']=[s for s in cmdline.split() if s.startswith(('msm_drm.dsi_display','mdss_mdp.panel='))]
    for name in FIRMWARE:
        path='/vendor/firmware/'+name
        before=call('sha256sum '+path)
        if before['exit_code']: raise ValueError('Firmware unavailable: '+name)
        data=call('cat '+path,binary=True)
        digest=hashlib.sha256(data).hexdigest()
        after=call('sha256sum '+path)
        if not 0<len(data)<=4*1024*1024 or before['stdout'].split()[0]!=digest or after['stdout'].split()[0]!=digest:
            raise ValueError('Firmware size/hash mismatch: '+name)
        (firmware/name).write_bytes(data)
        report['firmware'].append(dict(name=name,source=path,bytes=len(data),sha256=digest,redistribution_authorized=False))
    (out/'android-baseline.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(dict(gpu_model=report['queries']['gpu_model'],display_modes=report['queries']['display_modes'],
                         display_boot_arguments=report['display_boot_arguments'],firmware_files=len(report['firmware']),
                         firmware_total_bytes=sum(f['bytes'] for f in report['firmware'])),indent=2))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--serial',required=True)
    collect(parser.parse_args().serial)
