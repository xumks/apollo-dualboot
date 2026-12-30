"""Build the P5 statx variant. Save artifacts separately and restore cached source."""
from pathlib import Path
import difflib, json, shutil, sys
import prepare_persistent as pp
from prepare_kernel import sha

src=pp.WORK/'source/fs/stat.c'
original=src.read_bytes()
if sha(src)!='27f0314ed423802ca775ae4ccbab721a5271efa99cd5f34f875cb7735cc97762':
    raise ValueError('Unexpected fs/stat.c')
s=original.decode()
def change(old,new):
    global s
    if s.count(old)!=1: raise ValueError(old)
    s=s.replace(old,new)
change('#include <linux/uaccess.h>', '''#include <linux/uaccess.h>
#include "mount.h"
#define APOLLO_MOUNT_ROOT 0x2000ULL
#define APOLLO_MNT_ID 0x1000U''')
a=s.index('int vfs_statx(int dfd,')
b=s.index('EXPORT_SYMBOL(vfs_statx);',a)
body=s[a:b]
signature=body[:body.index('{')]
change(body,body.replace('int vfs_statx(', 'static int apollo_statx(').replace('u32 request_mask)','u32 request_mask, u64 *mount_id)').replace(
    'path_put(&path);','''if (!error && mount_id) {
        *mount_id = real_mount(path.mnt)->mnt_id;
        stat->attributes_mask |= APOLLO_MOUNT_ROOT;
        if (path.dentry == path.mnt->mnt_root)
            stat->attributes |= APOLLO_MOUNT_ROOT;
    }
    path_put(&path);''') + signature + '''{
    return apollo_statx(dfd, filename, flags, stat, request_mask, NULL);
}
''')
change('cp_statx(const struct kstat *stat, struct statx __user *buffer)', 'cp_statx(const struct kstat *stat, struct statx __user *buffer, u64 mount_id)')
change('tmp.stx_dev_minor = MINOR(stat->dev);','''tmp.stx_dev_minor = MINOR(stat->dev);
    BUILD_BUG_ON(offsetof(struct statx, __spare2) != 0x90);
    BUILD_BUG_ON(sizeof(struct statx) != 256);
    tmp.__spare2[0] = mount_id;
    tmp.stx_mask |= APOLLO_MNT_ID;''')
change('if (mask & STATX__RESERVED)','u64 mount_id = 0;\n\n    if (mask & STATX__RESERVED)')
change('error = vfs_statx(dfd, filename, flags, &stat, mask);','error = apollo_statx(dfd, filename, flags, &stat, mask, &mount_id);')
change('return cp_statx(&stat, buffer);','return cp_statx(&stat, buffer, mount_id);')
compat='--spawn' in sys.argv
access=compat or '--access' in sys.argv
dest=pp.ROOT/'artifacts'/('kernel-p5-spawn' if compat else 'kernel-p5-access' if access else 'kernel-p5-statx')
dest.mkdir(exist_ok=True)
for name in ['final.config','config-audit.json']:
    shutil.copyfile(pp.SAVED/name,dest/name)
pp.SAVED=dest
patch=pp.ROOT/('kernel/p5-spawn.patch' if compat else 'kernel/p5-access.patch' if access else 'kernel/p5-statx.patch')
edits={'fs/stat.c':(original.decode(),s)}
if access:
    for name,expected in [('fs/open.c','0d32a475109ae6ac0939fdd11eb468448d6fc9b848d630c1aa9d319e98551fa3'),
                          ('arch/arm64/kernel/sys.c','21e3ddc2759b1b3f69f89e2902d5bee85e02c4f72211531798f8a6a079280360')]:
        f=pp.WORK/'source'/name
        if sha(f)!=expected:raise ValueError(name)
        old=s=f.read_text()
        if name=='fs/open.c':
            signature='long do_faccessat(int dfd, const char __user *filename, int mode)'
            change(signature,'static long apollo_faccessat(int dfd, const char __user *filename, int mode, int flags)')
            change('if (mode & ~S_IRWXO)',"""if (flags & ~(AT_EMPTY_PATH | AT_SYMLINK_NOFOLLOW | 0x200 /* AT_EACCESS */))
        return -EINVAL;
    if (flags & AT_SYMLINK_NOFOLLOW)
        lookup_flags &= ~LOOKUP_FOLLOW;
    if (flags & AT_EMPTY_PATH)
        lookup_flags |= LOOKUP_EMPTY;
    if (mode & ~S_IRWXO)""")
            change('override_cred = prepare_creds();',"""if (flags & 0x200) {
        old_cred = NULL;
        override_cred = NULL;
        goto retry;
    }
    override_cred = prepare_creds();""")
            change('revert_creds(old_cred);\n\tput_cred(override_cred);',"""if (old_cred) {
        revert_creds(old_cred);
        put_cred(override_cred);
    }""")
            change('SYSCALL_DEFINE3(faccessat,',signature+"""
{
    return apollo_faccessat(dfd, filename, mode, 0);
}

SYSCALL_DEFINE4(faccessat2, int, dfd, const char __user *, filename, int, mode, int, flags)
{
    return apollo_faccessat(dfd, filename, mode, flags);
}

SYSCALL_DEFINE3(faccessat,""")
        else:
            change('const syscall_fn_t sys_call_table', 'asmlinkage long __arm64_sys_faccessat2(const struct pt_regs *);\nconst syscall_fn_t sys_call_table')
            change('#include <asm/unistd.h>\n};','#include <asm/unistd.h>\n    [439] = __arm64_sys_faccessat2,\n};')
        edits[name]=(old,s)
if compat:
    f=pp.WORK/'source/kernel/fork.c'
    if sha(f)!='5b4129925e8b696e0cb3f4f6da0f4a62e94442c1b6f849adf4adc7cee8697414':
        raise ValueError('Unexpected kernel/fork.c')
    old=s=f.read_text()
    hook='err = copy_struct_from_user(&args, sizeof(args), uargs, usize);'
    change(hook,hook+'''
    /* Reject a v2 CLONE_INTO_CGROUP request explicitly. This kernel only
     * has v1. Never discard the cgroup field or create a child here. */
    if (err == -E2BIG && usize == 88 && sizeof(args) == 80) {
        u64 requested;
        if (get_user(requested, &uargs->flags))
            return -EFAULT;
        if (requested & (1ULL << 33))
            return -EOPNOTSUPP;
    }''')
    edits['kernel/fork.c']=(old,s)
patch.write_text(''.join(''.join(difflib.unified_diff(a.splitlines(True),b.splitlines(True),'a/'+name,'b/'+name)) for name,(a,b) in edits.items()))
sys.argv=['prepare_persistent.py','--stage','compile','--jobs','8']
try:
    for name,(before,after) in edits.items():(pp.WORK/'source'/name).write_text(after)
    pp.main()
finally:
    for name,(before,after) in edits.items():(pp.WORK/'source'/name).write_text(before)
record=dest/'kernel-build.json'
info=json.loads(record.read_text())
info.update(patch_sha256=sha(patch),base_stat_sha256=sha(src))
record.write_text(json.dumps(info,indent=2))
