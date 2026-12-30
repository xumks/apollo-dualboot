"""Offline config contract tests; no kernel or device execution."""
import importlib.util
from pathlib import Path
import sys
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'kernel'))
spec=importlib.util.spec_from_file_location('prepare_kernel',ROOT/'kernel/prepare_kernel.py')
module=importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
import check_linked_kernel


class KernelConfigTests(unittest.TestCase):
    def test_fragment_replaces_enabled_storage(self):
        merged=module.merge('CONFIG_SCSI_UFSHCD=y\nCONFIG_USB_F_NCM=y\n', '# CONFIG_SCSI_UFSHCD is not set\n')
        values=module.parse_config(merged)
        self.assertEqual(values['CONFIG_SCSI_UFSHCD'],'n')
        self.assertEqual(values['CONFIG_USB_F_NCM'],'y')
        self.assertEqual(values['CONFIG_LOCALVERSION_AUTO'],'n')

    def test_storage_exclusions_do_not_waive_usb_contract(self):
        baseline='CONFIG_USB_STORAGE=y\nCONFIG_USB_DWC3=y\nCONFIG_USB_CONFIGFS_NCM=y\n'
        final='# CONFIG_USB_STORAGE is not set\nCONFIG_USB_DWC3=y\nCONFIG_USB_CONFIGFS_NCM=y\n'
        result=module.compare(baseline,final)
        self.assertTrue(result['protected_config_preserved'])
        broken=module.compare(baseline,final.replace('CONFIG_USB_DWC3=y','# CONFIG_USB_DWC3 is not set'))
        self.assertFalse(broken['protected_config_preserved'])

    def test_power_and_display_changes_are_rejected(self):
        baseline='CONFIG_DRM=y\nCONFIG_QPNP_SMB5=y\nCONFIG_NVMEM=y\n'
        final='CONFIG_DRM=y\n# CONFIG_QPNP_SMB5 is not set\nCONFIG_NVMEM=y\n'
        result=module.compare(baseline,final)
        self.assertFalse(result['protected_config_preserved'])
        self.assertIn('CONFIG_QPNP_SMB5',result['protected']['power']['changed'])

    def test_review_result_never_claims_hardware_validation(self):
        result=module.compare('CONFIG_DRM=y\n','CONFIG_DRM=y\n')
        self.assertFalse(result['hardware_validated'])
        self.assertFalse(result['runtime_ready'])

    def test_linked_symbol_check_requires_all_components(self):
        names=['ncm_alloc_inst','dwc3_msm_probe','dsi_display_dev_probe','smb5_probe','fg_gen4_probe']
        self.assertTrue(check_linked_kernel.symbol_checks(names)['selected_symbol_checks_passed'])
        self.assertFalse(check_linked_kernel.symbol_checks(names[:-1])['selected_symbol_checks_passed'])

    def test_linked_storage_symbol_is_a_blocker(self):
        names=['ncm_alloc_inst','dwc3_msm_probe','dsi_display_dev_probe','smb5_probe','fg_gen4_probe','ufshcd_probe_hba']
        report=check_linked_kernel.symbol_checks(names)
        self.assertFalse(report['selected_symbol_checks_passed'])
        self.assertTrue(report['forbidden_symbol_evidence']['ufs'])


if __name__=='__main__': unittest.main()
