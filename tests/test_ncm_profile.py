"""Ensure the temporary profile cannot widen the reviewed RAM-only archive."""
import json
from pathlib import Path
import stat
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'boot'))
from ncm_profile import EXTRAS, POLICY, check_archive
from test_ramfs import entries, ideal_config
from ramfs import newc


def profile_entries():
    files = entries()
    next(x for x in files if x['name']=='etc/apollo/policy.json')['data'] = json.dumps(POLICY).encode()
    return files + [dict(name=n, mode=stat.S_IFREG|0o600, data=v) for n,v in EXTRAS.items()]


class NcmProfileTests(unittest.TestCase):
    def test_valid_profile_retains_deployment_gate(self):
        result = check_archive(newc(profile_entries()), ideal_config())
        self.assertTrue(result['ncm_runtime_enabled'])
        self.assertFalse(result['deployment_allowed'])
        self.assertFalse(result['runtime_ready'])

    def test_wrong_controller_or_permissions_rejected(self):
        for change in ({'data': b'other-controller\n'}, {'mode': stat.S_IFREG|0o666}):
            files = profile_entries()
            next(x for x in files if x['name']=='etc/apollo/udc').update(change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                check_archive(newc(files), ideal_config())

    def test_policy_cannot_enable_shell(self):
        files = profile_entries()
        next(x for x in files if x['name']=='etc/apollo/policy.json')['data'] = json.dumps(dict(POLICY, remote_shell=True)).encode()
        with self.assertRaises(ValueError): check_archive(newc(files), ideal_config())

    def test_extra_executable_or_block_device_rejected(self):
        for extra in (dict(name='bin/sh', mode=stat.S_IFREG|0o755, data=b'shell'),
                      dict(name='dev/sda', mode=stat.S_IFBLK|0o600, rdev=(8,0))):
            with self.subTest(name=extra['name']), self.assertRaises(ValueError):
                check_archive(newc(profile_entries()+[extra]), ideal_config())
