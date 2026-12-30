"""Linux host only: unpack locked inputs and prepare a review kernel config.

No device tools, image packaging, or target execution. Download inputs separately.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'scripts'))
from ramfs import STORAGE, kernel_report, parse_config
from audit_sources import audit


def sha(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024*1024), b''): h.update(chunk)
    return h.hexdigest()


def unpack_locked(lock_path, destination, flatten):
    lock = json.loads(lock_path.read_text())
    archive = ROOT/'local/upstream'/lock['archive']
    if archive.stat().st_size != lock['bytes'] or sha(archive) != lock['sha256']:
        raise ValueError('Archive lock mismatch: ' + str(archive))
    marker = destination/'.apollo-source-lock'
    if destination.exists():
        if not marker.is_file() or marker.read_text() != lock['sha256']:
            raise ValueError('Existing extraction lacks expected source lock: ' + str(destination))
        return lock
    stage = destination.with_name(destination.name + '-extracting')
    stage.mkdir(parents=True, exist_ok=False)
    with tarfile.open(archive, 'r:gz') as tar:
        tar.extractall(stage, filter='data')
    if flatten:
        children = list(stage.iterdir())
        if len(children) != 1 or not children[0].is_dir(): raise ValueError('Unexpected source archive root')
        children[0].rename(destination)
        stage.rmdir()
    else: stage.rename(destination)
    marker.write_text(lock['sha256'])
    return lock


def merge(base, fragment):
    values = parse_config(base)
    values.update(parse_config(fragment))
    values['CONFIG_LOCALVERSION'] = '"-perf-apollo-ram-review"'
    values['CONFIG_LOCALVERSION_AUTO'] = 'n'
    return '\n'.join(f'# {k} is not set' if v == 'n' else f'{k}={v}' for k,v in values.items())+'\n'


def protected_groups(base):
    prefixes = {
        'display': ('CONFIG_DRM', 'CONFIG_BACKLIGHT', 'CONFIG_MSM_EXT_DISPLAY', 'CONFIG_QCOM_KGSL'),
        'power': ('CONFIG_PM', 'CONFIG_SUSPEND', 'CONFIG_CPU_IDLE', 'CONFIG_CPU_FREQ', 'CONFIG_THERMAL',
                  'CONFIG_QPNP', 'CONFIG_POWER_SUPPLY', 'CONFIG_REGULATOR', 'CONFIG_SPMI', 'CONFIG_QCOM_RPMH',
                  'CONFIG_QCOM_CLK_RPMH', 'CONFIG_COMMON_CLK', 'CONFIG_MSM_PM', 'CONFIG_PINCTRL', 'CONFIG_NVMEM'),
        'usb_shared': ('CONFIG_USB', 'CONFIG_EXTCON', 'CONFIG_TYPEC', 'CONFIG_PHY_QCOM_USB', 'CONFIG_GENERIC_PHY'),
        'platform': ('CONFIG_ARCH_KONA', 'CONFIG_ARCH_QCOM', 'CONFIG_MFD_SPMI_PMIC'),
    }
    return {group: {k:v for k,v in base.items() if v in ('y','m') and k.startswith(prefix) and k not in STORAGE}
            for group,prefix in prefixes.items()}


def compare(base_text, final_text):
    base, final = parse_config(base_text), parse_config(final_text)
    groups = protected_groups(base)
    protected = {group:dict(count=len(keys), changed={k:dict(before=v,after=final.get(k,'absent'))
                 for k,v in keys.items() if final.get(k) != v}) for group,keys in groups.items()}
    changes = {k:dict(before=base.get(k,'absent'),after=final.get(k,'absent'))
               for k in sorted(set(base)|set(final)) if base.get(k) != final.get(k)}
    return dict(kernel_profile=kernel_report(final_text), protected=protected, all_changes=changes,
                protected_config_preserved=all(not group['changed'] for group in protected.values()),
                hardware_validated=False, runtime_ready=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--stage', choices=('extract-source','extract','configure','compile'), required=True)
    parser.add_argument('--jobs', type=int, default=4)
    args = parser.parse_args()
    if sys.platform != 'linux': raise SystemExit('Run this host preparation tool in Linux / WSL')
    work = Path.home()/'.cache/apollo-dualboot/kernel-6b34d2476532'
    work.mkdir(parents=True,exist_ok=True)
    source, toolchain, output = work/'source', work/'clang-r596125', work/'out'
    source_lock = unpack_locked(ROOT/'kernel/source-lock.json',source,True)
    print('Locked source extracted: ' + str(source),flush=True)
    if args.stage == 'extract-source': return
    tool_lock = unpack_locked(ROOT/'kernel/toolchain-lock.json',toolchain,False)
    print('Locked toolchain extracted: ' + str(toolchain),flush=True)
    if args.stage == 'extract': return
    env = os.environ.copy()
    env.update(PATH=str(toolchain/'bin')+os.pathsep+env['PATH'],
               KBUILD_BUILD_USER='apollo',KBUILD_BUILD_HOST='offline',KBUILD_BUILD_VERSION='1',
               KBUILD_BUILD_TIMESTAMP='Mon Dec 28 00:00:00 UTC 2026', LC_ALL='C',TZ='UTC')
    clang_version = subprocess.check_output([str(toolchain/'bin/clang'),'--version'],env=env,text=True)
    if 'clang version 22.0.2' not in clang_version or 'r596125' not in clang_version:
        raise ValueError('Unexpected target compiler: '+clang_version)
    out_saved = ROOT/'artifacts/kernel-review'
    out_saved.mkdir(parents=True,exist_ok=True)
    make = ['make','-C',str(source),'O='+str(output),'ARCH=arm64','LLVM=1','LLVM_IAS=1',
            'CROSS_COMPILE=aarch64-linux-gnu-','CLANG_TRIPLE=aarch64-linux-gnu-',
            'HOSTCC=gcc','HOSTCXX=g++']
    if args.stage == 'configure':
        output.mkdir(exist_ok=True)
        baseline = (ROOT/'kernel/configs/apollo-lineage-baseline.config').read_text()
        fragment = (ROOT/'initramfs/storage-disabled.config').read_text()
        (output/'.config').write_text(merge(baseline,fragment))
        with (out_saved/'olddefconfig.log').open('w') as log:
            subprocess.run(make+['olddefconfig'],env=env,stdout=log,stderr=subprocess.STDOUT,check=True)
        final = (output/'.config').read_text()
        report = compare(baseline,final)
        source_audit = audit(source)
        (out_saved/'source-audit.json').write_text(json.dumps(source_audit,indent=2))
        report['display_make_overrides'] = source_audit['display_make_overrides']
        report['display_header_defines'] = source_audit['display_header_defines']
        report['compiler_identity_matches_backup'] = clang_version.splitlines()[0] == parse_config(baseline)['CONFIG_CC_VERSION_TEXT'].strip('"')
        plan = json.loads((ROOT/'kernel/build-plan.json').read_text())
        report['compiler_identity_matches_candidate_plan'] = clang_version.splitlines()[0] == plan['candidate_compiler_first_line']
        report['compiler_difference'] = plan['compiler_difference']
        report['config_contract_passed'] = (report['protected_config_preserved'] and
            report['kernel_profile']['profile_eligible'] and report['compiler_identity_matches_candidate_plan'] and
            not source_audit['missing'] and all(source_audit['display_make_overrides'].get(k)=='y' for k in
            ('CONFIG_DRM_MSM','CONFIG_DRM_MSM_SDE','CONFIG_DRM_MSM_DSI')))
        report.update(source_commit=source_lock['commit'],toolchain_commit=tool_lock['commit'],
                      compiler=clang_version,config_sha256=sha(output/'.config'),
                      baseline_sha256=sha(ROOT/'kernel/configs/apollo-lineage-baseline.config'),
                      fragment_sha256=sha(ROOT/'initramfs/storage-disabled.config'))
        (out_saved/'config-audit.json').write_text(json.dumps(report,indent=2))
        shutil.copyfile(output/'.config',out_saved/'final.config')
        shutil.copyfile(output/'.config',ROOT/'kernel/configs/apollo-ram-review.config')
        packages = subprocess.check_output(['dpkg-query','-W','-f=${Package}=${Version}\n',
                    'gcc','make','flex','bison','libssl-dev','libelf-dev','bc','python3','perl'],text=True)
        (out_saved/'host-packages.txt').write_text(packages)
        (out_saved/'build-environment.json').write_text(json.dumps(dict(make=make,compiler=clang_version,
          clang_sha256=sha(toolchain/'bin/clang'),lld_sha256=sha(toolchain/'bin/ld.lld'),environment={k:env[k] for k in
          ('KBUILD_BUILD_USER','KBUILD_BUILD_HOST','KBUILD_BUILD_VERSION','KBUILD_BUILD_TIMESTAMP','LC_ALL','TZ')}),indent=2))
        print(json.dumps({k:report[k] for k in ('kernel_profile','protected','config_sha256')},indent=2),flush=True)
        if not report['config_contract_passed']:
            raise SystemExit('Configuration audit has unresolved blockers')
    if args.stage == 'compile':
        saved = json.loads((out_saved/'config-audit.json').read_text())
        if sha(output/'.config') != saved['config_sha256'] or not saved['config_contract_passed']:
            raise ValueError('Configuration not approved by offline audit')
        with (out_saved/'compile.log').open('w') as log:
            subprocess.run(make+['-j'+str(max(1,min(args.jobs,8))),'Image','dtbs'],env=env,stdout=log,stderr=subprocess.STDOUT,check=True)
        image=output/'arch/arm64/boot/Image'
        shutil.copyfile(image,out_saved/'Image-UNTESTED')
        (out_saved/'kernel-build.json').write_text(json.dumps(dict(image_sha256=sha(image),bytes=image.stat().st_size,
             source_commit=source_lock['commit'],config_sha256=sha(output/'.config'),device_tested=False,runtime_ready=False),indent=2))
        print('Compiled raw kernel only; not packaged or booted',flush=True)


if __name__ == '__main__': main()
