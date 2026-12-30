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
dest=pp.ROOT/'artifacts/kernel-p5-statx'
dest.mkdir(exist_ok=True)
for name in ['final.config','config-audit.json']:
    shutil.copyfile(pp.SAVED/name,dest/name)
pp.SAVED=dest
patch=pp.ROOT/'kernel/p5-statx.patch'
patch.write_text(''.join(difflib.unified_diff(original.decode().splitlines(True),s.splitlines(True),'a/fs/stat.c','b/fs/stat.c')))
sys.argv=['prepare_persistent.py','--stage','compile','--jobs','8']
try:
    src.write_text(s)
    pp.main()
finally:
    src.write_bytes(original)
record=dest/'kernel-build.json'
info=json.loads(record.read_text())
info.update(patch_sha256=sha(patch),base_stat_sha256=sha(src))
record.write_text(json.dumps(info,indent=2))
