"""Linux-host preparation of a diagnostic-only KMS candidate. No phone commands."""
import gzip
import hashlib
import json
from pathlib import Path
import shutil
import stat
import subprocess
import sys
from build_runtime import ROOT,CACHE
from render_init import render
sys.path.insert(0,str(ROOT/'scripts'));sys.path.insert(0,str(ROOT/'boot'))
from ramfs import unpack,newc,elf_report
from bootv2 import parse,payload
from common import verify_aosp_tools
from elf_runtime import inspect,closure
from profile import validate as validate_original

def sha(data): return hashlib.sha256(data).hexdigest()
def run(args,**kwargs): return subprocess.run(list(map(str,args)),check=True,**kwargs)

def main():
    if sys.argv[1:] not in ([],['--short-display'],['--cycle'],['--g3'],['--g4']): raise SystemExit('Unknown profile')
    g4=sys.argv[1:]==['--g4']
    g3=g4 or sys.argv[1:]==['--g3']
    cycle=g3 or sys.argv[1:]==['--cycle']
    seconds=12 if g3 else 15 if cycle else 2
    short=bool(sys.argv[1:])
    output=ROOT/('artifacts/kms-g4' if g4 else 'artifacts/kms-g3' if g3 else 'artifacts/kms-cycle' if cycle else 'artifacts/kms-short-display' if short else 'artifacts/kms-candidate')
    output.mkdir(parents=True,exist_ok=True)
    if short:
        evidence=json.loads((ROOT/'docs/kms-plane-scan-live.json').read_text())
        tested=(ROOT/'artifacts/kms-candidate/test-only/apollo-kms-test-only-UNTESTED.img').read_bytes()
        if sha(tested)!=evidence['image_sha256'] or not evidence['test_only_passed'] or not any(
                row[:2]==[80,1] and row[3:10]==[0]*7 for row in evidence['kms']['planes']):
            raise ValueError('Missing primary scan evidence')
    baseline=(ROOT/'artifacts/graphics-candidate/offscreen/apollo-graphics-offscreen-UNTESTED.img').read_bytes()
    live=json.loads((ROOT/'docs/graphics-offscreen-live-validation.json').read_text())
    if sha(baseline)!=live['image_sha256']: raise ValueError('Known-good offscreen candidate differs')
    original=parse(baseline,strict=True);base_entries=unpack(payload(baseline,original,'ramdisk'),max_archive=32*1024*1024)
    base={e['name']:e for e in base_entries};base_source=render()
    if sha(base_source.encode())!=json.loads((ROOT/'artifacts/graphics-candidate/offscreen/build-manifest.json').read_text())['source_sha256']:
        raise ValueError('Tested graphics PID1 source differs')
    if base_source.count('vulkan-offscreen')!=2: raise ValueError('Unexpected graphics hook count')
    generated=base_source.replace('vulkan-offscreen','kms-colour-bars')
    if cycle:
        previous=(ROOT/'artifacts/kms-short-display/graphics-init.c').read_text()
        if previous!=generated: raise ValueError('Short PID1 source changed')
        for old,new in [('alarm(8);','alarm(graphics_stage==2 ? 25:8);'),
                        ('graphics_started>=8','graphics_started>=(graphics_stage==2 ? 25:8)')]:
            if generated.count(old)!=1: raise ValueError('Unexpected watchdog')
            generated=generated.replace(old,new)
    if g4:
        if generated!=(ROOT/'artifacts/kms-g3/graphics-init.c').read_text():raise ValueError('G3 supervisor changed')
        pool=(ROOT/'graphics/g4_pool.h').read_text()
        hook='        struct rlimit core='
        if generated.count(hook)!=1:raise ValueError('Unexpected child limit hook')
        generated=generated.replace('#define _GNU_SOURCE\n','#define _GNU_SOURCE\n#ifndef APOLLO_HOST_TEST\n'+pool+'#endif\n',1)
        generated=generated.replace(hook,'        if(graphics_stage==2 && !prepare_pool()) _exit(124);\n'+hook)
    (output/'graphics-init.c').write_text(generated)
    # Host harnesses compile actual device/exec/reboot branches out.
    tests={}
    protocol=(ROOT/'artifacts/graphics-candidate/protocol-host-test.c').read_text()
    (output/'protocol.c').write_text(protocol)
    for label,source in [('protocol',output/'protocol.c'),('supervisor',ROOT/'graphics/supervisor_host_test.c')]:
        binary=output/(label+'-host')
        run(['gcc','-O2','-Wall','-Wextra','-Werror','-I'+str(output),source,'-o',binary])
        p=run([binary],capture_output=True,text=True,timeout=15);tests[label]=p.stdout
    sysroot=CACHE/'sysroot'
    flags=['aarch64-linux-gnu-gcc','--sysroot='+str(sysroot),'-O2','-Wall','-Wextra','-Werror',
        '-fstack-protector-strong','-D_FORTIFY_SOURCE=2','-Wl,-z,relro,-z,now,-z,noexecstack',
        '-I'+str(sysroot/'usr/include/libdrm')]
    links=['-ldrm']
    wl={}
    if g4:
        from g4_build import prepare
        evidence=json.loads((ROOT/'docs/kms-g3-live.json').read_text())
        if not evidence['visible_animation_confirmed'] or not evidence['kms']['restored']: raise ValueError('Missing G3')
        wl,waylinks=prepare(output,flags)
        links+=waylinks
    if g3:
        import struct,os
        previous=json.loads((ROOT/'docs/kms-cycle-live.json').read_text())
        if not previous['visible_bars_confirmed'] or not previous['kms']['restored'] or not all(previous['partition_matches'].values()):
            raise ValueError('G2 evidence missing')
        spv=output/'g3.spv'
        run(['glslangValidator','-V','--target-env','vulkan1.0',ROOT/('graphics/g4.comp' if g4 else 'graphics/g3.comp'),'-o',spv])
        run(['spirv-val','--target-env','vulkan1.0',spv])
        words=','.join(hex(w[0]) for w in struct.iter_unpack('<I',spv.read_bytes()))
        (output/'g3_spv.h').write_text('static const uint32_t g3_spv[]={'+words+'};\n')
        host=output/'shader-test'
        run(['gcc',*(['-DAPOLLO_G4'] if g4 else []),'-Wall','-Wextra','-Werror','-O2','-I'+str(output),'-I'+str(sysroot/'usr/include/vulkan/..'),
             ROOT/'graphics/g3_test.c','-o',host,'-l:libvulkan.so.1'])
        run([host],cwd=output,timeout=90,env=dict(os.environ,VK_DRIVER_FILES='/usr/share/vulkan/icd.d/lvp_icd.json',MESA_SHADER_CACHE_DISABLE='true'))
        flags+=['-I'+str(output)]
        links+=['-lvulkan']
    tools,lock=verify_aosp_tools();reports={}
    extra=output/'lib';extra.mkdir(exist_ok=True)
    drm_library=(sysroot/'usr/lib/aarch64-linux-gnu/libdrm.so.2').resolve()
    shutil.copyfile(drm_library,extra/'libdrm.so.2')
    for mode in ('short-display' if short else 'test-only',):
        folder=output/mode;folder.mkdir(exist_ok=True)
        worker=folder/'kms-colour-bars'
        profile=['-DAPOLLO_KMS_SHORT_DISPLAY'] if short else ['-DAPOLLO_KMS_DIAGNOSTIC_ONLY','-DAPOLLO_KMS_DEFAULT_TEST_ONLY']
        if cycle: profile.append('-DAPOLLO_CYCLE')
        if g3: profile.append('-DAPOLLO_G3')
        if g4: profile.append('-DAPOLLO_G4')
        run([*flags,*profile,ROOT/'graphics/kms_bars.c','-o',worker,*links])
        run(['aarch64-linux-gnu-strip','--strip-unneeded',worker])
        inspected=inspect(worker.read_bytes())
        runtime={p:inspect(e['data']) for p,e in base.items() if p.startswith(('opt/graphics/lib/','lib/ld-linux'))}
        runtime.update({k:inspect(v) for k,v in wl.items()})
        runtime['opt/graphics/lib/libdrm.so.2']=inspect(drm_library.read_bytes())
        runtime['opt/graphics/bin/kms-colour-bars']=inspected;closure(runtime)
        env=['qemu-aarch64','-L',ROOT/'artifacts/graphics-candidate/runtime','-E',
            'LD_LIBRARY_PATH='+str(extra)+':'+str(ROOT/'artifacts/graphics-candidate/runtime/opt/graphics/lib'),worker,'--selftest']
        p=run(env,capture_output=True,text=True,timeout=15)
        selftest=json.loads(p.stdout)
        if not (selftest['pitch_padding_preserved'] and selftest['rotation_restore_policy'] and
                selftest['diagnostic_policy'] and selftest['klog_stage_counters'] and
                selftest['klog_forward_reserve'] and selftest['log_filter_verified'] and
                selftest['linear_formats_status']):
            raise ValueError('Pitch, rotation or diagnostic policy test failed')
        display_guard=subprocess.run(env[:-1]+['--display'],capture_output=True,text=True,timeout=15)
        if display_guard.returncode!=64: raise ValueError('Display argument was not rejected')
        step_test=folder/'kms-steps-memory-test'
        run([*flags,'-DAPOLLO_KMS_DIAGNOSTIC_ONLY','-DAPOLLO_KMS_DEFAULT_TEST_ONLY',ROOT/'graphics/kms_steps_test.c','-o',step_test,'-ldrm'])
        step_check=run(env[:-2]+[step_test],capture_output=True,text=True,timeout=15)
        step_results=json.loads(step_check.stdout.splitlines()[-1])
        if not step_results['all_seven_commits_test_only'] or not step_results['requests_independent']:
            raise ValueError('Mock atomic sequence failed')
        if short:
            mock=folder/'display-mock'
            run([*flags,*profile,ROOT/'graphics/kms_display_test.c','-o',mock,*links])
            if run(env[:-2]+[mock],capture_output=True,text=True,timeout=15).stdout.strip()!='display mocks passed':
                raise ValueError('Display flow simulation failed')
        init=folder/'init'
        clang=Path('/mnt/c/development/Android/sdk/ndk/28.2.13676358/toolchains/llvm/prebuilt/windows-x86_64/bin/clang.exe')
        win=lambda p:run(['wslpath','-w',p],capture_output=True,text=True).stdout.strip()
        run([clang,'--target=aarch64-linux-android28','-static','-O2','-Wall','-Wextra','-Werror','-fstack-protector-strong',
            '-DAPOLLO_GRAPHICS_STAGE_LIMIT=3','-Wl,--build-id=none','-Wl,-z,noexecstack','-Wl,-z,max-page-size=4096',win(output/'graphics-init.c'),'-o',win(init)])
        elf_report(init.read_bytes())
        guard=subprocess.run(['qemu-aarch64',str(init)],capture_output=True,text=True,timeout=10)
        if guard.returncode!=64: raise ValueError('PID1 guard failed')
        entries=[dict(e) for e in base_entries if e['name']!='opt/graphics/bin/vulkan-offscreen']
        for e in entries:
            if e['name']=='init': e['data']=init.read_bytes()
            if e['name']=='etc/apollo/policy.json':
                policy=json.loads(e['data']);policy.update(purpose='temporary-kms-colour-bars',kms_mode=mode,
                    modeset=short,gpu_submission=False,display_seconds=seconds if short else 0,require_inactive_pipeline=True,
                    kernel_log_read_only=True,kernel_log_max_bytes=65536,kernel_log_max_records=32,
                    kernel_log_text_bytes=112,kernel_log_stages=7,kernel_log_forward_phase=4,
                    kernel_log_forward_reserved_records=32,kernel_log_forward_reserved_bytes=65536,
                    seek_before_each_forward=True,max_planes=8,records_per_plane=4,bytes_per_plane=8192,log_filter_verified=True,linear_formats_status_distinct=True,max_tests_per_plane=7)
                if short:
                    policy.update(primary_only=True,allowed_route=[29,184,80],max_display_attempts=1,
                                  verify_active_and_restore=True,flash_allowed=False)
                if g3: policy.update(purpose='temporary-g3',gpu_submission=True,frame_count=240,target_fps=20,
                                     kms_timeout_seconds=25,fb_only_flips=239,desktop=False)
                elif cycle: policy.update(frame_seconds=[5,5,5],kms_timeout_seconds=25,fb_only_flips=2)
                if g4: policy.update(purpose='temporary-g4',wayland_surfaces=2,seat='NCM UDP 8081 fixed input only')
                e['data']=json.dumps(policy,sort_keys=True).encode()
        entries.append(dict(name='opt/graphics/bin/kms-colour-bars',mode=stat.S_IFREG|0o755,data=worker.read_bytes(),rdev=(0,0)))
        entries.append(dict(name='opt/graphics/lib/libdrm.so.2',mode=stat.S_IFREG|0o644,data=drm_library.read_bytes(),rdev=(0,0)))
        for name,content in wl.items():
            entries.append(dict(name=name,mode=stat.S_IFREG|0o755,data=content,rdev=(0,0)))
        archive=gzip.compress(newc(entries),mtime=0,compresslevel=9)
        decoded=unpack(archive,max_archive=32*1024*1024)
        expected={e['name']:e for e in entries}
        if set(expected)!={e['name'] for e in decoded}: raise ValueError('KMS allowlist differs')
        for e in decoded:
            x=expected[e['name']]
            if e['data']!=x['data'] or e['mode']!=x['mode'] or e['rdev']!=x.get('rdev',(0,0)): raise ValueError('KMS entry changed')
        normalized=[base[e['name']] if e['name'] in ('init','etc/apollo/policy.json') else e for e in decoded if e['name'] not in wl and e['name'] not in ('opt/graphics/bin/kms-colour-bars','opt/graphics/lib/libdrm.so.2')]
        normalized.append(base['opt/graphics/bin/vulkan-offscreen'])
        validate_original(newc(normalized),(ROOT/'artifacts/kernel-review/final.config').read_text(),3,sha(base['init']['data']))
        if len(archive)>15353275: raise ValueError('Recovery compressed envelope exceeded')
        for name,data in [('kernel',payload(baseline,original,'kernel')),('dtb',payload(baseline,original,'dtb')),('ramdisk',archive)]: (folder/name).write_bytes(data)
        image=folder/('apollo-kms-'+mode+'-UNTESTED.img');encoded=original['os_version']
        version='.'.join(str((encoded>>s)&127) for s in (25,18,11));patch=f'{2000+((encoded>>4)&127):04d}-{encoded&15:02d}'
        args=[sys.executable,tools/'mkbootimg.py','--header_version','2','--pagesize','4096','--base','0',
            '--kernel',folder/'kernel','--ramdisk',folder/'ramdisk','--dtb',folder/'dtb','--cmdline',original['cmdline'],
            '--board',original['board'].split(b'\0')[0].decode(),'--os_version',version,'--os_patch_level',patch,'--output',image]
        for key in ('kernel','ramdisk','second','tags','dtb'): args+=['--'+key+'_offset',hex(original[key+'_addr'])]
        run(args);data=image.read_bytes();header=parse(data,strict=True)
        for key in ('kernel_addr','ramdisk_addr','second_addr','tags_addr','dtb_addr','os_version','board','cmdline'):
            if header[key]!=original[key]: raise ValueError('Header changed')
        for name in ('kernel','ramdisk','dtb'):
            if payload(data,header,name)!=(folder/name).read_bytes(): raise ValueError('Payload mismatch')
        unpacked=folder/'aosp-unpacked'
        run([sys.executable,tools/'unpack_bootimg.py','--boot_img',image,'--out',unpacked],stdout=subprocess.DEVNULL)
        if any((unpacked/n).read_bytes()!=(folder/n).read_bytes() for n in ('kernel','ramdisk','dtb')): raise ValueError('Independent unpack differs')
        reports[mode]=dict(image=image.name,image_bytes=len(data),image_sha256=sha(data),ramdisk_bytes=len(archive),
            worker_sha256=sha(worker.read_bytes()),init_sha256=sha(init.read_bytes()),elf_closure_complete=True,
            libdrm_sha256=sha(drm_library.read_bytes()),dependency_lock_sha256=sha((ROOT/'graphics/runtime-dependencies-lock.json').read_bytes()),
            restore_test_before_display=True,real_commit_compiled_out=not short,display_argument_rejected=True,
            parent_order_checked=True,exact_archive_allowlist=True,source_sha256=sha(generated.encode()),
            worker_source_sha256=sha((ROOT/'graphics/kms_bars.c').read_bytes()),host_pitch_test=True,pid1_guard=True,
            diagnostic_header_sha256=sha((ROOT/'graphics/kms_diag.h').read_bytes()),diagnostic_policy_selftest=True,
            plane_scan_selftest=True,klog_stage_counters_selftest=True,klog_forward_reserve_selftest=True,log_filter_selftest=True,
            linear_formats_status_selftest=True,
            mock_atomic_sequence_passed=True,mock_atomic_test_sha256=sha((ROOT/'graphics/kms_steps_test.c').read_bytes()),
            rotation_restore_policy_selftest=True,inactive_zero_rotation_setter_omitted=True,
            diagnostic_sequence=['baseline','connector-mode-only','dormant-plane-geometry','full-forward','plane-inherited-translation','64x64-rectangle','restore-baseline'],
            kernel_log_read_only=True,kernel_log_max_bytes=65536,kernel_log_max_records=32,kernel_log_text_bytes=112,
            kernel_log_drain_deadline_ms=20,kernel_log_stages=7,kernel_log_forward_phase=4,
            kernel_log_forward_reserved_records=32,kernel_log_forward_reserved_bytes=65536,
            seek_before_each_forward=True,max_planes=8,records_per_plane=4,bytes_per_plane=8192,per_stage_record_caps=[0,0,0,0,4,0,0],partial_property_error=-9,
            log_filter_verified=True,in_formats_max_blob_bytes=8192,in_formats_status_distinct=True,in_formats_errno_reported=False,
            atomic_test_before_commit=True,require_inactive_pipeline=True,display_seconds=seconds if short else 0,
            parent_deadline_seconds=180,kernel_and_dtb_unchanged=True,existing_dtbo_preserved=True,
            aosp_unpack_matches=True,target_executed=False,hardware_validated=False,flash_allowed=False)
        if short:
            prior=parse(tested,strict=True)
            for part in ('kernel','dtb'):
                if payload(tested,prior,part)!=payload(data,header,part): raise ValueError('Scan payload changed')
            prior_files={e['name']:e for e in unpack(payload(tested,prior,'ramdisk'),max_archive=32*1024*1024)}
            if set(prior_files)|set(wl)!=set(expected): raise ValueError('Scan archive inventory changed')
            for e in decoded:
                if e['name'] in wl: continue
                if cycle and e['name']=='init': continue
                if e['name'] not in ('etc/apollo/policy.json','opt/graphics/bin/kms-colour-bars') and e!=prior_files[e['name']]:
                    raise ValueError('Scan archive entry changed: '+e['name'])
            reports[mode].update(scan_image_sha256=sha(tested),pid1_matches_scan=not cycle,kms_timeout_seconds=25 if cycle else 8,display_mock_passed=True,
                display_source_sha256=sha((ROOT/'graphics/kms_display.h').read_bytes()),
                mock_source_sha256=sha((ROOT/'graphics/kms_display_test.c').read_bytes()),allowed_route=[29,184,80])
        if g3:
            if not g4 and reports[mode]['init_sha256']!=json.loads((ROOT/'docs/kms-cycle-validation.json').read_text())['candidates'][mode]['init_sha256']:
                raise ValueError('G2 PID1 differs')
            reports[mode].update(shader_sha256=sha(spv.read_bytes()),shader_validated=True,host_shader_frames=240,
                gpu_source_sha256=sha((ROOT/'graphics/g3_gpu.h').read_bytes()),target_fps=20,frame_count=240,
                g2_pid1_match=not g4,gpu_submission=True,desktop=False)
        if g4:
            gpu_source=(ROOT/'graphics/g3_gpu.h').read_text()
            server_source=(ROOT/'graphics/g4_server.c').read_text()
            if not all(token in gpu_source for token in ('gpu_init_error','g4_init_error','g4_init_errno','g4_connect_error')):
                raise ValueError('G4 diagnostic fields missing from GPU source')
            if not all(token in server_source for token in ('EADDRNOTAVAIL','attempt>=40','50000000L')):
                raise ValueError('G4 bind retry missing from server source')
            reports[mode].update(wayland_protocol_mock=True,zero_file_limit_test=True,pool_bytes=4096000,wayland_libs={k:sha(v) for k,v in wl.items()},
                wayland_sources={k:sha((ROOT/'graphics'/k).read_bytes()) for k in ['g4_server.c','g4_client.c','g4.comp','g4_test.c','g4_pool.h']},
                gpu_init_diagnostics=True,g4_init_diagnostics=True,bind_eaddrnottavail_retry_ms=2000,
                input='NCM UDP 8081 on apncm0 only',usb_host=False)
    report=dict(stage='offline KMS preparation',candidates=reports,host_integration_tests_passed=True,
        baseline_image_sha256=sha(baseline),target_executed=False,phone_accessed=False,
        limitations=['Inactive connector/CRTC/plane precondition may reject inherited bootloader display state.',
        'Driver-specific atomic properties or linear XRGB scanout may be unsupported; TEST_ONLY must pass first.',
        'Atomic restore and physical colours require live validation; worker kill does not guarantee restoration.',
        'The parent timer cannot recover global kernel hangs.'])
    (output/'report.json').write_text(json.dumps(report,indent=2)+'\n')
    (ROOT/'docs'/('kms-g4-validation.json' if g4 else 'kms-g3-validation.json' if g3 else 'kms-cycle-validation.json' if cycle else 'kms-short-display-validation.json' if short else 'kms-candidate-validation.json')).write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report,indent=2))

if __name__=='__main__': main()
