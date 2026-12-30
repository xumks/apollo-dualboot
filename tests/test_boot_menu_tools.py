"""Guards on the boot-menu restore tooling.

The tools rewrite the boot partition and nothing else, and they must verify what
they wrote before rebooting.  These checks are cheap and catch the two mistakes
that would hurt on a real device: touching recovery/dtbo, and trusting a write
without reading it back.
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ANDROID_TOOL = ROOT / 'tools' / 'android' / 'apollo-boot-menu.sh'
LINUX_TOOL = ROOT / 'tools' / 'apollo-menu-install.sh'
FASTBOOT_TOOL = ROOT / 'tools' / 'restore-menu-fastboot.sh'


class AndroidToolTest(unittest.TestCase):
    def setUp(self):
        self.text = ANDROID_TOOL.read_text()

    def test_default_menu_hash_is_a_full_sha256(self):
        match = re.search(r'^EXPECT_DEFAULT=([0-9a-f]{64})$', self.text, re.M)
        self.assertIsNotNone(match, 'EXPECT_DEFAULT must pin a full sha256')

    def test_only_the_boot_partition_is_written(self):
        writes = [line for line in self.text.splitlines()
                  if re.search(r'\bdd\b.*\bof=', line)]
        self.assertTrue(writes, 'the tool must write the boot partition')
        for line in writes:
            self.assertIn('$BOOT', line)
            self.assertNotIn('recovery', line)
            self.assertNotIn('dtbo', line)

    def test_write_is_read_back_before_reboot(self):
        self.assertIn('cmp -n', self.text)
        verify = self.text.index('cmp -n')
        reboot = self.text.rindex('reboot')
        self.assertLess(verify, reboot, 'verification must happen before reboot')

    def test_rolls_back_when_the_write_fails(self):
        self.assertIn('putting the previous image back', self.text)


class LinuxToolTest(unittest.TestCase):
    def setUp(self):
        self.text = LINUX_TOOL.read_text()

    def test_refuses_a_hash_mismatch(self):
        self.assertIn('does not match expected', self.text)

    def test_verifies_the_partition(self):
        self.assertIn('cmp -n', self.text)

    def test_does_not_touch_recovery_or_dtbo(self):
        self.assertNotIn('by-partlabel/recovery', self.text)
        self.assertNotIn('by-partlabel/dtbo', self.text)


class FastbootToolTest(unittest.TestCase):
    def setUp(self):
        self.text = FASTBOOT_TOOL.read_text()

    def test_flashes_boot_only(self):
        flashes = re.findall(r'"\$FB" flash (\w+)', self.text)
        self.assertEqual(flashes, ['boot'])

    def test_verifies_the_image_before_flashing(self):
        self.assertIn('sha256', self.text)
        self.assertLess(self.text.index('hash mismatch'), self.text.index('flash boot'))


if __name__ == '__main__':
    unittest.main()
