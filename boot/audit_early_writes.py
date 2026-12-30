"""Selected-source early-boot side-effect audit, on the Linux host only.

This is evidence collection and a review classification, not a no-write proof.
"""
import hashlib
import json
from pathlib import Path
import re
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
from ramfs import kernel_report,parse_config

GROUPS = {
 'pid1_boundary':dict(paths=['init/main.c'],pattern=r'do_basic_setup|do_initcalls|run_init_process|kernel_init_freeable',
    assessment='Driver initcalls can execute before the initramfs PID 1 inventory guard.'),
 'pmic_fuel_gauge':dict(paths=['drivers/power/supply/qcom/qpnp-fg-gen4.c'],pattern=r'nvmem_device_write|fg_gen4_clear_sdam|fg_gen4_probe',
    assessment='Retained fuel-gauge paths can change PMIC SDAM state. Not UFS user-sector writes.'),
 'charger_registers':dict(paths=['drivers/power/supply/qcom/qpnp-smb5.c'],pattern=r'smb5_probe|smblib_init|smblib_write|smblib_masked_write|smblib_batch_write',
    assessment='Retained charger probe/configuration writes PMIC registers; physical effects cannot be excluded offline.'),
 'restart_and_boot_reason':dict(paths=['drivers/power/reset/msm-poweroff.c','drivers/power/reset/Makefile',
          'drivers/input/misc/qpnp-power-on.c'],pattern=r'pon_store|regmap_write|spmi_ext_register_writel|scm|download|dload|restart|panic_notifier',
    assessment='Restart/fault and boot-reason paths may touch PMIC or firmware state. Registration is not evidence of an actual reset.'),
 'persistent_ram_logs':dict(paths=['fs/pstore/ram.c'],pattern=r'ramoops_probe|persistent_ram_write|pstore_register|console',
    assessment='ramoops/pstore retains data in reserved RAM across some resets; it is not a UFS filesystem.'),
 'subsystem_firmware':dict(paths=['drivers/soc/qcom/peripheral-loader.c','drivers/soc/qcom/subsys-pil-tz.c',
        'drivers/soc/qcom/pil-q6v5.c','drivers/soc/qcom/subsystem_restart.c'],
    pattern=r'request_firmware|auth_and_reset|scm|subsystem_restart|panic|dload',
    assessment='Subsystem/secure-firmware calls have side effects beyond what the block-device guard can prove.'),
 'usermode_helpers':dict(paths=['kernel/umh.c'],pattern=r'STATIC_USERMODEHELPER|sub_info->path|call_usermodehelper_exec',
    assessment='An empty static usermode-helper path is configured; archive has no module or firmware helper programs.'),
}


def main():
    source=Path.home()/'.cache/apollo-dualboot/kernel-6b34d2476532/source'
    config=(ROOT/'artifacts/kernel-review/final.config').read_bytes()
    values=parse_config(config.decode())
    report=dict(source_commit='6b34d24765327d746074c8e53b5ad0d24a51acc7',
      config_sha256=hashlib.sha256(config).hexdigest(),kernel_profile=kernel_report(config.decode()),groups={},
      key_config={key:values.get(key,'absent') for key in ('CONFIG_PSTORE_RAM','CONFIG_PSTORE_PMSG','CONFIG_NVMEM_SPMI_SDAM',
         'CONFIG_QPNP_FG_GEN4','CONFIG_QPNP_SMB5','CONFIG_POWER_RESET_QCOM','CONFIG_MSM_SUBSYSTEM_RESTART',
         'CONFIG_MSM_PIL','CONFIG_QCOM_SCM_DOWNLOAD_MODE_DEFAULT','CONFIG_STATIC_USERMODEHELPER',
         'CONFIG_STATIC_USERMODEHELPER_PATH','CONFIG_PANIC_TIMEOUT','CONFIG_CMDLINE','CONFIG_CMDLINE_EXTEND')},
      no_persistent_write_guarantee=False,exact_xiaomi_abl_source_available=False,
      unresolved=['Exact Xiaomi ABL handling and any pre-kernel persistent updates',
                  'Secure firmware, watchdog, PMIC NVMEM and fault paths',
                  'Runtime DTB/DTBO choice, load addresses, board power state and firmware availability'],
      runtime_ready=False,device_commands_run=False)
    for name,item in GROUPS.items():
        hits,files,missing=[],{},[]
        for relative in item['paths']:
            path=source/relative
            if not path.is_file(): missing.append(relative); continue
            data=path.read_bytes()
            files[relative]=hashlib.sha256(data).hexdigest()
            for number,line in enumerate(data.decode(errors='replace').splitlines(),1):
                if re.search(item['pattern'],line):
                    hits.append(dict(path=relative,line=number,text=line.strip()[:180]))
        report['groups'][name]=dict(assessment=item['assessment'],files=files,missing=missing,
                                   selected_matches=hits[:100],match_count=len(hits),exhaustive=False)
    out=ROOT/'artifacts/boot-review/early-write-audit.json'
    out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(report,indent=2))
    print(json.dumps(dict(groups={k:dict(matches=v['match_count'],missing=v['missing']) for k,v in report['groups'].items()},
                         no_persistent_write_guarantee=False,runtime_ready=False),indent=2))


if __name__=='__main__': main()
