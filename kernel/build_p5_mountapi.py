"""P5 kernel variant: backport the new mount API (fsopen/fsconfig/fsmount/
move_mount/open_tree) onto the 6b34d247 4.19 tree and rebuild.

The tree already carries the fs_context infrastructure (fs/fs_context.c,
shmem/ramfs init_fs_context), so only the syscall layer, mount-fd plumbing and
the mount_setattr-era ABI constants are missing.  systemd 261 refuses to start
any service without a credential tmpfs because fsmount_credentials_fs() has no
fallback for ENOSYS; this fills that gap.

The same build teaches utimensat() the AT_EMPTY_PATH flag, which systemd's
futimens_opath() uses on O_PATH descriptors (udevd reported the EINVAL as
"Failed to touch /run/udev/queue").

Only the WSL build cache is modified, and it is restored in finally.
"""
from pathlib import Path
import difflib, json, shutil, subprocess, sys
import prepare_persistent as pp
from prepare_kernel import sha

SRC = pp.WORK / 'source'
DEST = pp.ROOT / 'artifacts' / 'kernel-p5-mountapi'
PATCH = pp.ROOT / 'kernel' / 'p5-mountapi.patch'
BASE_PATCHES = ['p5-spawn.patch']  # cumulative statx + faccessat2 + clone3 stack

EXPECT = {
    'fs/namespace.c': '01de602754155960da624cadb71cb7d44dbbccc0003bf0f7aa3fecce69376482',
    'fs/fs_context.c': '19e9beb7dfb542b299b6150fa39131be957aecbe8ee8a6ea4d89617c9742a35d',
    'fs/file_table.c': '73e0c97f290afe1b609e157650df3507b01c32899d3d70e38bc23d34d75a5e41',
    'fs/Makefile': 'd0b9f0631d906b0875f2cad556f60055f8c525625873021416c0aa6cc7211032',
    'include/linux/fs.h': 'fcf290043aeacfd14f85f1d6cf18d8e660c02e6ea673768babd597c09fb1f0f5',
    'include/linux/fs_context.h': 'c500b491bff3345b308bf98dac710ba04dab846c26561a385740c0185670f316',
    'include/linux/mount.h': 'ec9eeadd9d37a33034c0cf1b98e5700338ed88e8a71b4e00d31320d709ef1fd1',
    'include/uapi/asm-generic/unistd.h': '096fb9d1f8fe30a50a8a5a349c8b130836b6f3cb6cb2c2c9c78c3af105023e23',
    'fs/mount.h': 'a23a9bccff4c598fd1277c08388e3221b6226dd73d415e08627329b0d8df0164',
    'fs/proc/root.c': '663a7218c0f7305a94681ec3d4f96b73d402f9d1c8aca9e12dbc45438e49d2c2',
    'fs/utimes.c': 'fea198d8e9a2a8ed1122e805d906ede75ed720b3783e953590284c0caf1b2057',
    # Only compiled once KEXEC is switched on; see the rename below.
    'arch/arm64/kernel/cpu-reset.h': 'c7d9da4ab58312ee110640c0d415476ec9067a55bd0970c2c023b7155bef2a4d',
    'arch/arm64/kernel/machine_kexec.c': '9a9992c5e4d71d22988fefba951eb2e9ed4150fc1551d991550b18e90717759f',
    'arch/arm64/kernel/relocate_kernel.S': '6f60ba56bc469f1267361087e8ac839508591647ddf176c35e7f8bd3d9f011ab',
}

EXTRA_EXPECT = {}  # variants may add further pristine files, {path: sha256}
EXTRA_EDITS = {}   # variants may add further edits, {path: callable(base_text) -> text}

MOUNT_H_CONSTANTS = r'''
#ifndef APOLLO_MOUNT_API_CONSTANTS
#define APOLLO_MOUNT_API_CONSTANTS
/*
 * Apollo P5: new mount API ABI constants (values fixed by the upstream UAPI;
 * this tree predates include/uapi/linux/mount.h having them).
 */
#define OPEN_TREE_CLONE		0x00000001
#define OPEN_TREE_CLOEXEC	0x00080000	/* == O_CLOEXEC on arm64 */

#define MOVE_MOUNT_F_SYMLINKS		0x00000001
#define MOVE_MOUNT_F_AUTOMOUNTS		0x00000002
#define MOVE_MOUNT_F_EMPTY_PATH		0x00000004
#define MOVE_MOUNT_T_SYMLINKS		0x00000010
#define MOVE_MOUNT_T_AUTOMOUNTS		0x00000020
#define MOVE_MOUNT_T_EMPTY_PATH		0x00000040
#define MOVE_MOUNT__MASK		0x00000077

#define FSOPEN_CLOEXEC		0x00000001

enum fsconfig_command {
	FSCONFIG_SET_FLAG	= 0,
	FSCONFIG_SET_STRING	= 1,
	FSCONFIG_SET_BINARY	= 2,
	FSCONFIG_SET_PATH	= 3,
	FSCONFIG_SET_PATH_EMPTY	= 4,
	FSCONFIG_SET_FD		= 5,
	FSCONFIG_CMD_CREATE	= 6,
	FSCONFIG_CMD_RECONFIGURE = 7,
};

#define FSMOUNT_CLOEXEC		0x00000001

#define MOUNT_ATTR_RDONLY	0x00000001
#define MOUNT_ATTR_NOSUID	0x00000002
#define MOUNT_ATTR_NODEV	0x00000004
#define MOUNT_ATTR_NOEXEC	0x00000008
#define MOUNT_ATTR__ATIME	0x00000070
#define MOUNT_ATTR_RELATIME	0x00000000
#define MOUNT_ATTR_NOATIME	0x00000010
#define MOUNT_ATTR_STRICTATIME	0x00000020
#define MOUNT_ATTR_NODIRATIME	0x00000080

extern void dissolve_on_fput(struct vfsmount *mnt);
extern struct vfsmount *vfs_create_mount(struct fs_context *fc);
#endif /* APOLLO_MOUNT_API_CONSTANTS */
'''

NAMESPACE_APPEND = r'''
/* ===================================================================
 * Apollo P5: backport of the new mount API syscalls.  The fs_context
 * layer already exists in this tree; this adds the mount-fd plumbing
 * used by fsopen()/fsmount()/move_mount()/open_tree().
 * =================================================================== */

void dissolve_on_fput(struct vfsmount *mnt)
{
	struct mnt_namespace *ns;

	namespace_lock();
	lock_mount_hash();
	ns = real_mount(mnt)->mnt_ns;
	if (ns) {
		if (is_anon_ns(ns))
			umount_tree(real_mount(mnt), UMOUNT_CONNECTED);
		else
			ns = NULL;
	}
	unlock_mount_hash();
	namespace_unlock();
	if (ns)
		free_mnt_ns(ns);
}

/* vfs_create_mount() already exists in this tree and is reused here. */

static struct mount *apollo_clone_mount(struct path *path, bool recursive)
{
	struct mount *old = real_mount(path->mnt);
	struct mount *mnt;

	if (IS_MNT_UNBINDABLE(old))
		return ERR_PTR(-EINVAL);
	if (!check_mnt(old) && path->dentry->d_op != &ns_dentry_operations)
		return ERR_PTR(-EINVAL);

	if (recursive)
		mnt = copy_tree(old, path->dentry, CL_COPY_MNT_NS_FILE);
	else
		mnt = clone_mnt(old, path->dentry, 0);
	if (!IS_ERR(mnt))
		mnt->mnt.mnt_flags &= ~MNT_LOCKED;
	return mnt;
}

static struct file *open_detached_copy(struct path *path, bool recursive)
{
	struct user_namespace *user_ns = current->nsproxy->mnt_ns->user_ns;
	struct mnt_namespace *ns = alloc_mnt_ns(user_ns, true);
	struct mount *mnt, *p;
	struct file *file;

	if (IS_ERR(ns))
		return ERR_CAST(ns);

	namespace_lock();
	mnt = apollo_clone_mount(path, recursive);
	if (IS_ERR(mnt)) {
		namespace_unlock();
		free_mnt_ns(ns);
		return ERR_CAST(mnt);
	}

	lock_mount_hash();
	for (p = mnt; p; p = next_mnt(p, mnt)) {
		p->mnt_ns = ns;
		ns->mounts++;
	}
	ns->root = mnt;
	list_add(&mnt->mnt_list, &ns->list);
	mntget(&mnt->mnt);
	unlock_mount_hash();
	namespace_unlock();

	mntput(path->mnt);
	path->mnt = &mnt->mnt;
	file = dentry_open(path, O_PATH, current_cred());
	if (IS_ERR(file))
		dissolve_on_fput(path->mnt);
	else
		file->f_mode |= FMODE_NEED_UNMOUNT;
	return file;
}

SYSCALL_DEFINE3(open_tree, int, dfd, const char __user *, filename, unsigned, flags)
{
	struct file *file;
	struct path path;
	int lookup_flags = LOOKUP_AUTOMOUNT | LOOKUP_FOLLOW;
	bool detached = flags & OPEN_TREE_CLONE;
	int error;
	int fd;

	if (flags & ~(AT_EMPTY_PATH | AT_NO_AUTOMOUNT | 0x8000 /* AT_RECURSIVE */ |
		      AT_SYMLINK_NOFOLLOW | OPEN_TREE_CLONE | OPEN_TREE_CLOEXEC))
		return -EINVAL;

	if ((flags & (0x8000 /* AT_RECURSIVE */ | OPEN_TREE_CLONE)) == 0x8000)
		return -EINVAL;

	if (flags & AT_NO_AUTOMOUNT)
		lookup_flags &= ~LOOKUP_AUTOMOUNT;
	if (flags & AT_SYMLINK_NOFOLLOW)
		lookup_flags &= ~LOOKUP_FOLLOW;
	if (flags & AT_EMPTY_PATH)
		lookup_flags |= LOOKUP_EMPTY;

	if (detached && !may_mount())
		return -EPERM;

	fd = get_unused_fd_flags(flags & O_CLOEXEC);
	if (fd < 0)
		return fd;

	error = user_path_at(dfd, filename, lookup_flags, &path);
	if (unlikely(error)) {
		file = ERR_PTR(error);
	} else {
		if (detached)
			file = open_detached_copy(&path, flags & 0x8000 /* AT_RECURSIVE */);
		else
			file = dentry_open(&path, O_PATH, current_cred());
		path_put(&path);
	}
	if (IS_ERR(file)) {
		put_unused_fd(fd);
		return PTR_ERR(file);
	}
	fd_install(fd, file);
	return fd;
}

SYSCALL_DEFINE3(fsmount, int, fs_fd, unsigned int, flags, unsigned int, attr_flags)
{
	struct mnt_namespace *ns;
	struct fs_context *fc;
	struct file *file;
	struct path newmount;
	struct mount *mnt;
	struct fd f;
	unsigned int mnt_flags = 0;
	long ret;

	if (!may_mount())
		return -EPERM;

	if (flags & ~FSMOUNT_CLOEXEC)
		return -EINVAL;

	if (attr_flags & ~(MOUNT_ATTR_RDONLY | MOUNT_ATTR_NOSUID |
			   MOUNT_ATTR_NODEV | MOUNT_ATTR_NOEXEC |
			   MOUNT_ATTR__ATIME | MOUNT_ATTR_NODIRATIME))
		return -EINVAL;

	if (attr_flags & MOUNT_ATTR_RDONLY)
		mnt_flags |= MNT_READONLY;
	if (attr_flags & MOUNT_ATTR_NOSUID)
		mnt_flags |= MNT_NOSUID;
	if (attr_flags & MOUNT_ATTR_NODEV)
		mnt_flags |= MNT_NODEV;
	if (attr_flags & MOUNT_ATTR_NOEXEC)
		mnt_flags |= MNT_NOEXEC;
	if (attr_flags & MOUNT_ATTR_NODIRATIME)
		mnt_flags |= MNT_NODIRATIME;

	switch (attr_flags & MOUNT_ATTR__ATIME) {
	case MOUNT_ATTR_STRICTATIME:
		break;
	case MOUNT_ATTR_NOATIME:
		mnt_flags |= MNT_NOATIME;
		break;
	case MOUNT_ATTR_RELATIME:
		mnt_flags |= MNT_RELATIME;
		break;
	default:
		return -EINVAL;
	}

	f = fdget(fs_fd);
	if (!f.file)
		return -EBADF;

	ret = -EINVAL;
	if (f.file->f_op != &fscontext_fops)
		goto err_fsfd;

	fc = f.file->private_data;

	ret = mutex_lock_interruptible(&fc->uapi_mutex);
	if (ret < 0)
		goto err_fsfd;

	ret = -EINVAL;
	if (!fc->root)
		goto err_unlock;

	ret = -EPERM;
	if (mount_too_revealing(fc->root->d_sb, (int *)&mnt_flags)) {
		pr_warn("VFS: Mount too revealing\n");
		goto err_unlock;
	}

	ret = -EBUSY;
	if (fc->phase != FS_CONTEXT_AWAITING_MOUNT)
		goto err_unlock;

	ret = -EPERM;
	if ((fc->sb_flags & SB_MANDLOCK) && !may_mandlock())
		goto err_unlock;

	newmount.mnt = vfs_create_mount(fc);
	if (IS_ERR(newmount.mnt)) {
		ret = PTR_ERR(newmount.mnt);
		goto err_unlock;
	}
	newmount.dentry = dget(fc->root);
	newmount.mnt->mnt_flags = mnt_flags;

	vfs_clean_context(fc);

	ns = alloc_mnt_ns(current->nsproxy->mnt_ns->user_ns, true);
	if (IS_ERR(ns)) {
		ret = PTR_ERR(ns);
		goto err_path;
	}
	mnt = real_mount(newmount.mnt);
	mnt->mnt_ns = ns;
	ns->root = mnt;
	ns->mounts = 1;
	list_add(&mnt->mnt_list, &ns->list);
	mntget(newmount.mnt);

	file = dentry_open(&newmount, O_PATH, fc->cred);
	if (IS_ERR(file)) {
		dissolve_on_fput(newmount.mnt);
		ret = PTR_ERR(file);
		goto err_path;
	}
	file->f_mode |= FMODE_NEED_UNMOUNT;

	ret = get_unused_fd_flags((flags & FSMOUNT_CLOEXEC) ? O_CLOEXEC : 0);
	if (ret >= 0)
		fd_install(ret, file);
	else
		fput(file);

err_path:
	path_put(&newmount);
err_unlock:
	mutex_unlock(&fc->uapi_mutex);
err_fsfd:
	fdput(f);
	return ret;
}

static int apollo_do_move_mount(struct mount *old, struct path *new_path)
{
	struct mnt_namespace *ns = old->mnt_ns;
	struct mount *p;
	struct mountpoint *mp;
	int err;

	mp = lock_mount(new_path);
	if (IS_ERR(mp))
		return PTR_ERR(mp);

	p = real_mount(new_path->mnt);
	err = -EINVAL;
	if (!check_mnt(p))
		goto out;
	if (!is_mounted(&old->mnt))
		goto out;
	if (!is_anon_ns(ns))
		goto out;
	if (old->mnt.mnt_flags & MNT_LOCKED)
		goto out;
	if (d_is_dir(new_path->dentry) != d_is_dir(old->mnt.mnt_root))
		goto out;
	if (IS_MNT_SHARED(p) && tree_contains_unbindable(old))
		goto out;
	for (; mnt_has_parent(p); p = p->mnt_parent)
		if (p == old)
			goto out;

	lock_mount_hash();
	list_del_init(&old->mnt_list);
	unlock_mount_hash();
	err = attach_recursive_mnt(old, real_mount(new_path->mnt), mp, NULL);
	if (err) {
		lock_mount_hash();
		list_add(&old->mnt_list, &ns->list);
		unlock_mount_hash();
		goto out;
	}
	list_del_init(&old->mnt_expire);
out:
	unlock_mount(mp);
	if (!err)
		free_mnt_ns(ns);
	return err;
}

SYSCALL_DEFINE5(move_mount,
		int, from_dfd, const char __user *, from_pathname,
		int, to_dfd, const char __user *, to_pathname,
		unsigned int, flags)
{
	struct path from_path, to_path;
	unsigned int lflags;
	int ret;

	if (!may_mount())
		return -EPERM;

	if (flags & ~MOVE_MOUNT__MASK)
		return -EINVAL;

	lflags = 0;
	if (flags & MOVE_MOUNT_F_SYMLINKS)
		lflags |= LOOKUP_FOLLOW;
	if (flags & MOVE_MOUNT_F_AUTOMOUNTS)
		lflags |= LOOKUP_AUTOMOUNT;
	if (flags & MOVE_MOUNT_F_EMPTY_PATH)
		lflags |= LOOKUP_EMPTY;

	ret = user_path_at(from_dfd, from_pathname, lflags, &from_path);
	if (ret < 0)
		return ret;

	lflags = 0;
	if (flags & MOVE_MOUNT_T_SYMLINKS)
		lflags |= LOOKUP_FOLLOW;
	if (flags & MOVE_MOUNT_T_AUTOMOUNTS)
		lflags |= LOOKUP_AUTOMOUNT;
	if (flags & MOVE_MOUNT_T_EMPTY_PATH)
		lflags |= LOOKUP_EMPTY;

	ret = user_path_at(to_dfd, to_pathname, lflags, &to_path);
	if (ret < 0)
		goto out_from;

	ret = apollo_do_move_mount(real_mount(from_path.mnt), &to_path);

	path_put(&to_path);
out_from:
	path_put(&from_path);
	return ret;
}
'''

FS_CONTEXT_APPEND = r'''
/*
 * Apollo P5: reset a context after fsmount() so that fsconfig() may be used to
 * reconfigure the just-created superblock (tmpfs read-only credentials fs).
 */
void vfs_clean_context(struct fs_context *fc)
{
	if (fc->need_free && fc->ops && fc->ops->free)
		fc->ops->free(fc);
	fc->need_free = false;
	fc->fs_private = NULL;
	fc->s_fs_info = NULL;
	fc->sb_flags = 0;
	security_free_mnt_opts(&fc->security);
	kfree(fc->source);
	fc->source = NULL;

	fc->purpose = FS_CONTEXT_FOR_RECONFIGURE;
	fc->phase = FS_CONTEXT_AWAITING_RECONF;
}
EXPORT_SYMBOL(vfs_clean_context);

int finish_clean_context(struct fs_context *fc)
{
	int error;

	if (fc->phase != FS_CONTEXT_AWAITING_RECONF)
		return 0;

	if (fc->fs_type->init_fs_context)
		error = fc->fs_type->init_fs_context(fc);
	else
		error = legacy_init_fs_context(fc);
	if (unlikely(error)) {
		fc->phase = FS_CONTEXT_FAILED;
		return error;
	}
	fc->need_free = true;
	fc->phase = FS_CONTEXT_RECONF_PARAMS;
	return 0;
}
EXPORT_SYMBOL(finish_clean_context);
'''

FSOPEN_C = r'''// SPDX-License-Identifier: GPL-2.0-or-later
/* Filesystem access-by-fd: Apollo P5 backport of fsopen()/fsconfig().
 *
 * Derived from the upstream new-mount-API implementation for this 4.19 tree,
 * which already provides fs_context, shmem and ramfs init_fs_context support.
 * The fc_log interface does not exist here, so read() reports ENODATA.
 */
#include <linux/fs_context.h>
#include <linux/fs_parser.h>
#include <linux/slab.h>
#include <linux/string.h>
#include <linux/uaccess.h>
#include <linux/syscalls.h>
#include <linux/security.h>
#include <linux/anon_inodes.h>
#include <linux/namei.h>
#include <linux/file.h>
#include <linux/mount.h>
#include "internal.h"
#include "mount.h"

static ssize_t fscontext_read(struct file *file, char __user *buf,
			      size_t len, loff_t *pos)
{
	return -ENODATA;
}

static int fscontext_release(struct inode *inode, struct file *file)
{
	struct fs_context *fc = file->private_data;

	if (fc) {
		file->private_data = NULL;
		put_fs_context(fc);
	}
	return 0;
}

const struct file_operations fscontext_fops = {
	.read		= fscontext_read,
	.release	= fscontext_release,
	.llseek		= no_llseek,
};

static int fscontext_create_fd(struct fs_context *fc, unsigned int o_flags)
{
	int fd;

	fd = anon_inode_getfd("[fscontext]", &fscontext_fops, fc,
			      O_RDWR | o_flags);
	if (fd < 0)
		put_fs_context(fc);
	return fd;
}

SYSCALL_DEFINE2(fsopen, const char __user *, _fs_name, unsigned int, flags)
{
	struct file_system_type *fs_type;
	struct fs_context *fc;
	const char *fs_name;
	int ret;

	if (!ns_capable(current->nsproxy->mnt_ns->user_ns, CAP_SYS_ADMIN))
		return -EPERM;
	if (flags & ~FSOPEN_CLOEXEC)
		return -EINVAL;

	fs_name = strndup_user(_fs_name, PAGE_SIZE);
	if (IS_ERR(fs_name))
		return PTR_ERR(fs_name);
	fs_type = get_fs_type(fs_name);
	kfree(fs_name);
	if (!fs_type)
		return -ENODEV;

	fc = fs_context_for_mount(fs_type, 0);
	put_filesystem(fs_type);
	if (IS_ERR(fc))
		return PTR_ERR(fc);

	ret = fscontext_create_fd(fc, flags & FSOPEN_CLOEXEC ? O_CLOEXEC : 0);
	return ret;
}

static int vfs_fsconfig_locked(struct fs_context *fc, int cmd,
			       struct fs_parameter *param)
{
	struct super_block *sb;
	int ret;

	ret = finish_clean_context(fc);
	if (ret)
		return ret;

	switch (cmd) {
	case FSCONFIG_CMD_CREATE:
		if (fc->phase != FS_CONTEXT_CREATE_PARAMS)
			return -EBUSY;
		if (!ns_capable(fc->user_ns, CAP_SYS_ADMIN))
			return -EPERM;
		fc->phase = FS_CONTEXT_CREATING;
		ret = vfs_get_tree(fc);
		if (ret)
			break;
		sb = fc->root->d_sb;
		ret = security_sb_kern_mount(sb);
		if (unlikely(ret)) {
			fc_drop_locked(fc);
			break;
		}
		up_write(&sb->s_umount);
		fc->phase = FS_CONTEXT_AWAITING_MOUNT;
		return 0;
	case FSCONFIG_CMD_RECONFIGURE:
		if (fc->phase != FS_CONTEXT_RECONF_PARAMS)
			return -EBUSY;
		fc->phase = FS_CONTEXT_RECONFIGURING;
		sb = fc->root->d_sb;
		if (!ns_capable(sb->s_user_ns, CAP_SYS_ADMIN)) {
			ret = -EPERM;
			break;
		}
		down_write(&sb->s_umount);
		ret = reconfigure_super(fc);
		up_write(&sb->s_umount);
		if (ret)
			break;
		vfs_clean_context(fc);
		return 0;
	default:
		if (fc->phase != FS_CONTEXT_CREATE_PARAMS &&
		    fc->phase != FS_CONTEXT_RECONF_PARAMS)
			return -EBUSY;
		return vfs_parse_fs_param(fc, param);
	}
	fc->phase = FS_CONTEXT_FAILED;
	return ret;
}

SYSCALL_DEFINE5(fsconfig,
		int, fd,
		unsigned int, cmd,
		const char __user *, _key,
		const void __user *, _value,
		int, aux)
{
	struct fs_context *fc;
	struct fd f;
	int ret;
	struct fs_parameter param = {
		.type	= fs_value_is_undefined,
	};

	if (fd < 0)
		return -EINVAL;

	switch (cmd) {
	case FSCONFIG_SET_FLAG:
		if (!_key || _value || aux)
			return -EINVAL;
		break;
	case FSCONFIG_SET_STRING:
		if (!_key || !_value || aux)
			return -EINVAL;
		break;
	case FSCONFIG_SET_BINARY:
		if (!_key || !_value || aux <= 0 || aux > 1024 * 1024)
			return -EINVAL;
		break;
	case FSCONFIG_SET_PATH:
	case FSCONFIG_SET_PATH_EMPTY:
		if (!_key || !_value || (aux != AT_FDCWD && aux < 0))
			return -EINVAL;
		break;
	case FSCONFIG_SET_FD:
		if (!_key || _value || aux < 0)
			return -EINVAL;
		break;
	case FSCONFIG_CMD_CREATE:
	case FSCONFIG_CMD_RECONFIGURE:
		if (_key || _value || aux)
			return -EINVAL;
		break;
	default:
		return -EOPNOTSUPP;
	}

	f = fdget(fd);
	if (!f.file)
		return -EBADF;
	ret = -EINVAL;
	if (f.file->f_op != &fscontext_fops)
		goto out_f;

	fc = f.file->private_data;
	if (fc->ops == &legacy_fs_context_ops) {
		switch (cmd) {
		case FSCONFIG_SET_BINARY:
		case FSCONFIG_SET_PATH:
		case FSCONFIG_SET_PATH_EMPTY:
		case FSCONFIG_SET_FD:
			ret = -EOPNOTSUPP;
			goto out_f;
		}
	}

	if (_key) {
		param.key = strndup_user(_key, 256);
		if (IS_ERR(param.key)) {
			ret = PTR_ERR(param.key);
			goto out_f;
		}
	}

	switch (cmd) {
	case FSCONFIG_SET_FLAG:
		param.type = fs_value_is_flag;
		break;
	case FSCONFIG_SET_STRING:
		param.type = fs_value_is_string;
		param.string = strndup_user(_value, 256);
		if (IS_ERR(param.string)) {
			ret = PTR_ERR(param.string);
			goto out_key;
		}
		param.size = strlen(param.string);
		break;
	case FSCONFIG_SET_BINARY:
		param.type = fs_value_is_blob;
		param.size = aux;
		param.blob = memdup_user_nul(_value, aux);
		if (IS_ERR(param.blob)) {
			ret = PTR_ERR(param.blob);
			goto out_key;
		}
		break;
	case FSCONFIG_SET_PATH:
		param.type = fs_value_is_filename;
		param.name = getname_flags(_value, 0, NULL);
		if (IS_ERR(param.name)) {
			ret = PTR_ERR(param.name);
			goto out_key;
		}
		param.dirfd = aux;
		param.size = strlen(param.name->name);
		break;
	case FSCONFIG_SET_PATH_EMPTY:
		param.type = fs_value_is_filename_empty;
		param.name = getname_flags(_value, LOOKUP_EMPTY, NULL);
		if (IS_ERR(param.name)) {
			ret = PTR_ERR(param.name);
			goto out_key;
		}
		param.dirfd = aux;
		param.size = strlen(param.name->name);
		break;
	case FSCONFIG_SET_FD:
		param.type = fs_value_is_file;
		ret = -EBADF;
		param.file = fget(aux);
		if (!param.file)
			goto out_key;
		break;
	default:
		break;
	}

	ret = mutex_lock_interruptible(&fc->uapi_mutex);
	if (ret == 0) {
		ret = vfs_fsconfig_locked(fc, cmd, &param);
		mutex_unlock(&fc->uapi_mutex);
	}

	switch (cmd) {
	case FSCONFIG_SET_STRING:
	case FSCONFIG_SET_BINARY:
		kfree(param.string);
		break;
	case FSCONFIG_SET_PATH:
	case FSCONFIG_SET_PATH_EMPTY:
		if (param.name)
			putname(param.name);
		break;
	case FSCONFIG_SET_FD:
		if (param.file)
			fput(param.file);
		break;
	default:
		break;
	}
out_key:
	kfree(param.key);
out_f:
	fdput(f);
	return ret;
}
'''

UNISTD_ADD = r'''#define __NR_open_tree 428
__SYSCALL(__NR_open_tree, sys_open_tree)
#define __NR_move_mount 429
__SYSCALL(__NR_move_mount, sys_move_mount)
#define __NR_fsopen 430
__SYSCALL(__NR_fsopen, sys_fsopen)
#define __NR_fsconfig 431
__SYSCALL(__NR_fsconfig, sys_fsconfig)
#define __NR_fsmount 432
__SYSCALL(__NR_fsmount, sys_fsmount)
'''


def line_index(text, needle, count=1):
    lines = text.split('\n')
    hits = [i for i, line in enumerate(lines) if needle in line]
    if len(hits) != count:
        raise ValueError('%r matched %d lines, expected %d' % (needle, len(hits), count))
    return lines, hits


def insert_after(text, needle, block):
    lines, hits = line_index(text, needle)
    lines.insert(hits[0] + 1, block)
    return '\n'.join(lines)


def replace_line(text, needle, newline):
    lines, hits = line_index(text, needle)
    lines[hits[0]] = newline
    return '\n'.join(lines)


def patch_alloc_mnt_ns(text):
    lines, hits = line_index(text, 'static struct mnt_namespace *alloc_mnt_ns(struct user_namespace *user_ns)')
    lines[hits[0]] = 'static struct mnt_namespace *alloc_mnt_ns(struct user_namespace *user_ns, bool anon)'
    text = '\n'.join(lines)

    lines, hits = line_index(text, 'new_ns = kmalloc(sizeof(struct mnt_namespace), GFP_KERNEL);')
    lines[hits[0]] = '\tnew_ns = kzalloc(sizeof(struct mnt_namespace), GFP_KERNEL);'
    text = '\n'.join(lines)

    lines, hits = line_index(text, 'ret = ns_alloc_inum(&new_ns->ns);')
    start = hits[0]
    lines, hits = line_index('\n'.join(lines), 'new_ns->seq = atomic64_add_return(1, &mnt_ns_seq);')
    end = hits[0]
    block = [
        '\tif (!anon) {',
        '\t\tret = ns_alloc_inum(&new_ns->ns);',
        '\t\tif (ret) {',
        '\t\t\tkfree(new_ns);',
        '\t\t\tdec_mnt_namespaces(ucounts);',
        '\t\t\treturn ERR_PTR(ret);',
        '\t\t}',
        '\t}',
        '\tnew_ns->ns.ops = &mntns_operations;',
        '\tif (!anon)',
        '\t\tnew_ns->seq = atomic64_add_return(1, &mnt_ns_seq);',
    ]
    lines[start:end + 1] = block
    return '\n'.join(lines)


def patch_free_mnt_ns(text):
    lines, hits = line_index(text, 'static void free_mnt_ns(struct mnt_namespace *ns)')
    idx = hits[0]
    if 'ns_free_inum(&ns->ns);' in lines[idx + 2]:
        lines[idx + 2] = '\tif (!is_anon_ns(ns))\n\t\tns_free_inum(&ns->ns);'
    else:
        for i in range(idx, idx + 8):
            if 'ns_free_inum(&ns->ns);' in lines[i]:
                lines[i] = '\tif (!is_anon_ns(ns))\n\t\tns_free_inum(&ns->ns);'
                break
        else:
            raise ValueError('ns_free_inum not found in free_mnt_ns')
    return '\n'.join(lines)


def build():
    expect = dict(EXPECT)
    expect.update(EXTRA_EXPECT)
    originals = {}
    for name, digest in expect.items():
        f = SRC / name
        if not f.exists():
            raise ValueError('missing ' + name)
        if sha(f) != digest:
            raise ValueError('unexpected ' + name)
        originals[name] = f.read_text()

    base_files = ['fs/stat.c', 'fs/open.c', 'arch/arm64/kernel/sys.c', 'kernel/fork.c']
    for name in base_files:
        originals[name] = (SRC / name).read_text()

    # The new mount API must stack on the proven P5 statx/access/clone3 work.
    try:
        for name in BASE_PATCHES:
            p = pp.ROOT / 'kernel' / name
            r = subprocess.run(['patch', '-p1', '--forward', '--batch',
                                '--no-backup-if-mismatch', '-i', str(p)],
                               cwd=str(SRC), capture_output=True, text=True)
            if r.returncode != 0:
                raise RuntimeError('base patch %s failed: %s %s' % (name, r.stdout, r.stderr))
        if '__arm64_sys_faccessat2' not in (SRC / 'arch/arm64/kernel/sys.c').read_text():
            raise RuntimeError('base P5 stack did not apply')
    except Exception:
        for name, text in originals.items():
            (SRC / name).write_text(text)
        raise

    base = {name: (SRC / name).read_text() for name in expect}
    base_shas = {name: sha(pp.ROOT / 'kernel' / name) for name in BASE_PATCHES}

    edits = {}

    # fs/namespace.c
    s = base['fs/namespace.c']
    s = patch_alloc_mnt_ns(s)
    s = s.replace('alloc_mnt_ns(user_ns)', 'alloc_mnt_ns(user_ns, false)')
    s = s.replace('alloc_mnt_ns(&init_user_ns)', 'alloc_mnt_ns(&init_user_ns, false)')
    s = patch_free_mnt_ns(s)
    s = s.rstrip('\n') + '\n' + NAMESPACE_APPEND
    edits['fs/namespace.c'] = s

    # fs/fs_context.c
    s = base['fs/fs_context.c']
    s = insert_after(s, 'fc->fs_type\t= get_filesystem(fs_type);',
                     '\tmutex_init(&fc->uapi_mutex);\n\tfc->phase = FS_CONTEXT_CREATE_PARAMS;')
    s = s.rstrip('\n') + '\n' + FS_CONTEXT_APPEND
    edits['fs/fs_context.c'] = s

    # fs/file_table.c
    s = base['fs/file_table.c']
    s = insert_after(s, '\tdput(dentry);',
                     '\tif (file->f_mode & FMODE_NEED_UNMOUNT)\n\t\tdissolve_on_fput(mnt);')
    edits['fs/file_table.c'] = s

    # fs/Makefile
    s = base['fs/Makefile']
    s = replace_line(s, 'fs_types.o fs_context.o fs_parser.o',
                     '\t\tfs_types.o fs_context.o fs_parser.o fsopen.o')
    edits['fs/Makefile'] = s

    # include/linux/fs.h
    s = base['include/linux/fs.h']
    s = insert_after(s, '#define FMODE_NOACCOUNT',
                     '#define FMODE_NEED_UNMOUNT\t((__force fmode_t)0x40000000)')
    edits['include/linux/fs.h'] = s

    # include/linux/fs_context.h
    s = base['include/linux/fs_context.h']
    s = insert_after(s, '#include <linux/errno.h>', '#include <linux/mutex.h>')
    s = insert_after(s, 'struct path;', '''
enum fs_context_phase {
	FS_CONTEXT_CREATE_PARAMS,	/* Loading params for sb creation */
	FS_CONTEXT_CREATING,		/* A superblock is being created */
	FS_CONTEXT_AWAITING_MOUNT,	/* Superblock created, awaiting fsmount() */
	FS_CONTEXT_AWAITING_RECONF,	/* Awaiting initialisation for reconfiguration */
	FS_CONTEXT_RECONF_PARAMS,	/* Loading params for reconfiguration */
	FS_CONTEXT_RECONFIGURING,	/* Reconfiguring the superblock */
	FS_CONTEXT_FAILED,		/* Failed to correctly transition a context */
};
''')
    s = insert_after(s, 'struct file_system_type\t*fs_type;',
                     '\tstruct mutex\t\tuapi_mutex;\t/* Userspace access mutex */')
    s = insert_after(s, 'unsigned int\t\tlsm_flags;',
                     '\tenum fs_context_phase\tphase:8;\t/* The phase the context is in */')
    s = insert_after(s, 'extern void put_fs_context(struct fs_context *fc);', '''
extern const struct fs_context_operations legacy_fs_context_ops;
extern void vfs_clean_context(struct fs_context *fc);
extern int finish_clean_context(struct fs_context *fc);''')
    edits['include/linux/fs_context.h'] = s

    # include/linux/mount.h
    s = base['include/linux/mount.h']
    s = insert_after(s, 'struct file_system_type;', 'struct fs_context;')
    s = s.rstrip('\n') + '\n' + MOUNT_H_CONSTANTS
    edits['include/linux/mount.h'] = s

    # include/uapi/asm-generic/unistd.h
    s = base['include/uapi/asm-generic/unistd.h']
    s = s.replace('#undef __NR_syscalls', UNISTD_ADD + '\n#undef __NR_syscalls', 1)
    edits['include/uapi/asm-generic/unistd.h'] = s

    # fs/mount.h
    s = base['fs/mount.h']
    s = insert_after(s, '#define MNT_NS_INTERNAL ERR_PTR(-EINVAL) /* distinct from any mnt_namespace */', '''static inline bool is_anon_ns(struct mnt_namespace *ns)
{
	return ns && ns->seq == 0;
}

extern const struct file_operations fscontext_fops;
''')
    edits['fs/mount.h'] = s

    # fs/proc/root.c: accept the 5.8 hidepid names used by systemd's
    # ProtectProc= (systemd 261 mounts procfs with hidepid=invisible).
    s = base['fs/proc/root.c']
    s = s.replace('Opt_gid, Opt_hidepid, Opt_err,',
                  'Opt_gid, Opt_hidepid, Opt_hidepid_invisible, Opt_hidepid_noaccess, Opt_err,')
    s = s.replace('\t{Opt_hidepid, "hidepid=%u"},',
                  '\t{Opt_hidepid, "hidepid=%u"},\n'
                  '\t{Opt_hidepid_invisible, "hidepid=invisible"},\n'
                  '\t{Opt_hidepid_noaccess, "hidepid=noaccess"},')
    s = s.replace('''\t\t\tpid->hide_pid = option;
\t\t\tbreak;''', '''\t\t\tpid->hide_pid = option;
\t\t\tbreak;
\t\tcase Opt_hidepid_invisible:
\t\t\tpid->hide_pid = HIDEPID_INVISIBLE;
\t\t\tbreak;
\t\tcase Opt_hidepid_noaccess:
\t\t\tpid->hide_pid = HIDEPID_NO_ACCESS;
\t\t\tbreak;''')
    edits['fs/proc/root.c'] = s

    # fs/utimes.c: accept AT_EMPTY_PATH (upstream 5.8) so that
    # utimensat(fd, "", ts, AT_EMPTY_PATH) works. systemd's futimens_opath()
    # uses exactly that form for O_PATH descriptors, and 4.19 rejected the
    # flag with EINVAL, which is what udevd reported as
    # "Failed to touch /run/udev/queue: Invalid argument".
    s = base['fs/utimes.c']
    s = replace_line(s, 'if (flags & ~AT_SYMLINK_NOFOLLOW)',
                     '\tif (flags & ~(AT_SYMLINK_NOFOLLOW | AT_EMPTY_PATH))')
    s = replace_line(s, 'if (flags & AT_SYMLINK_NOFOLLOW)',
                     '\t\tif (flags & (AT_SYMLINK_NOFOLLOW | AT_EMPTY_PATH))')
    s = insert_after(s, 'lookup_flags |= LOOKUP_FOLLOW;',
                     '\t\tif (flags & AT_EMPTY_PATH)\n\t\t\tlookup_flags |= LOOKUP_EMPTY;')
    edits['fs/utimes.c'] = s

    # arch/arm64/kernel/cpu-reset.h and machine_kexec.c: this vendor tree keeps
    # two incompatible cpu_soft_restart() helpers.  mm/proc.S defines the older
    # two-argument form that proc-fns.h declares, while cpu-reset.h carries the
    # four-argument inline that machine_kexec.c calls.  Nothing built either one
    # while KEXEC was off, so the clash never surfaced.  Rename the inline only
    # and leave the vendor symbol in mm/proc.S untouched.
    s = base['arch/arm64/kernel/cpu-reset.h']
    s = s.replace('cpu_soft_restart(unsigned long entry,',
                  'apollo_cpu_soft_restart(unsigned long entry,')
    edits['arch/arm64/kernel/cpu-reset.h'] = s

    s = base['arch/arm64/kernel/machine_kexec.c']
    s = s.replace('cpu_soft_restart(reboot_code_buffer_phys,',
                  'apollo_cpu_soft_restart(reboot_code_buffer_phys,')
    # This tree predates the kimage->arch.dtb plumbing (upstream 5.4), so the new
    # image was started with x0 = 0 and never saw a device tree: the jump either
    # hung or reset, and the phone fell back into the boot partition.  Locate the
    # DTB segment that kexec-tools loaded by its magic and hand it over in x0.
    s = s.replace(
        '\tapollo_cpu_soft_restart(reboot_code_buffer_phys, kimage->head, kimage->start, 0);',
        '\t{\n'
        '\t\tphys_addr_t dtb = 0;\n'
        '\t\tunsigned long i;\n'
        '\n'
        '\t\tfor (i = 0; i < kimage->nr_segments; i++) {\n'
        '\t\t\tif (kimage->segment[i].memsz < sizeof(u32))\n'
        '\t\t\t\tcontinue;\n'
        '\t\t\tif (*(const __be32 *)phys_to_virt(kimage->segment[i].mem) ==\n'
        '\t\t\t    cpu_to_be32(0xd00dfeed)) {\n'
        '\t\t\t\tdtb = kimage->segment[i].mem;\n'
        '\t\t\t\tbreak;\n'
        '\t\t\t}\n'
        '\t\t}\n'
        '\n'
        '\t\tapollo_cpu_soft_restart(reboot_code_buffer_phys, kimage->head,\n'
        '\t\t\t\t\tkimage->start, dtb);\n'
        '\t}')
    edits['arch/arm64/kernel/machine_kexec.c'] = s

    # The relocate stub used to clear x0 before entering the new image.  Keep the
    # DTB address in a scratch register and place it in x0 instead.
    s = base['arch/arm64/kernel/relocate_kernel.S']
    s = s.replace("\tmov\tx13, xzr\t\t\t/* x13 = copy dest */",
                  "\tmov\tx13, xzr\t\t\t/* x13 = copy dest */\n"
                  "\tmov\tx19, x2\t\t\t/* x19 = dtb */")
    s = s.replace("\t/* Start new image. */\n"
                  "\tmov\tx0, xzr\n",
                  "\t/* Start new image with the DTB in x0. */\n"
                  "\tmov\tx0, x19\n")
    edits['arch/arm64/kernel/relocate_kernel.S'] = s

    # new file
    new_file = FSOPEN_C

    for name, edit in EXTRA_EDITS.items():
        edits[name] = edit(base[name])

    patch = ''
    for name in expect:
        patch += ''.join(difflib.unified_diff(
            base[name].splitlines(True), edits[name].splitlines(True),
            'a/' + name, 'b/' + name))
    patch += ''.join(difflib.unified_diff(
        [], new_file.splitlines(True), '/dev/null', 'b/fs/fsopen.c'))
    PATCH.write_text(patch)

    DEST.mkdir(parents=True, exist_ok=True)
    for name in ['final.config', 'config-audit.json']:
        shutil.copyfile(pp.ROOT / 'artifacts' / 'kernel-p5-spawn' / name, DEST / name)

    print('patch written to', PATCH)
    sys.argv = ['prepare_persistent.py', '--stage', 'compile', '--jobs', '8']
    try:
        for name, text in edits.items():
            (SRC / name).write_text(text)
        (SRC / 'fs/fsopen.c').write_text(new_file)
        pp.SAVED = DEST
        pp.main()
    finally:
        for name, text in originals.items():
            (SRC / name).write_text(text)
        if (SRC / 'fs/fsopen.c').exists():
            (SRC / 'fs/fsopen.c').unlink()

    record = DEST / 'kernel-build.json'
    info = json.loads(record.read_text())
    info.update(patch_sha256=sha(PATCH), base_patches=base_shas)
    record.write_text(json.dumps(info, indent=2))


if __name__ == '__main__':
    build()
