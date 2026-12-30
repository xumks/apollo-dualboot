"""The timeout experiment must never send the explicit return command."""
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'boot'))
import monitor_ncm


class TimeoutMonitorTests(unittest.TestCase):
    def test_timeout_observer_only_gets_status_then_observes_android(self):
        status=dict(profile='temporary-ncm-validation',root='RAM',block_devices=0,
                    kernel='4.19-apollo-ram-review',return_in_seconds=1)
        adapter=dict(ifIndex=84)
        absent=SimpleNamespace(returncode=1,stdout='')
        returned=SimpleNamespace(returncode=0,stdout='1\n24.0-20261107-NIGHTLY-apollon\nandroid-boot-id\n')
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            (root/'artifacts/ncm-validation').mkdir(parents=True)
            with patch.object(monitor_ncm,'ROOT',root), \
                 patch.object(sys,'argv',['monitor_ncm','--mode','timeout','--seconds','5']), \
                 patch.object(monitor_ncm,'interfaces',side_effect=[[adapter],[]]), \
                 patch.object(monitor_ncm,'request',return_value=status) as request, \
                 patch.object(monitor_ncm.subprocess,'run',side_effect=[absent,returned]), \
                 patch.object(monitor_ncm.time,'sleep'), patch('builtins.print'):
                monitor_ncm.main()
            request.assert_called_once_with(84,'GET','/status')
            result=json.loads((root/'artifacts/ncm-validation/live-ncm-timeout.json').read_text())
            self.assertEqual(result['return_post_attempts'],0)
            self.assertFalse(result['return_requested'])
            self.assertEqual(result['android_return']['boot_completed'],'1')
