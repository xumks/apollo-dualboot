"""Do not promote incomplete, truncated or software results to GPU success."""
import copy
import json
from pathlib import Path
import sys
import unittest
import tempfile
from types import SimpleNamespace
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'graphics'))
import monitor_results
from monitor_results import assess


class ResultTests(unittest.TestCase):
    def fixture(self):
        status=dict(profile='temporary-graphics-validation',root='RAM',block_devices=0,kernel='4.19-apollo-ram-review')
        bodies=[dict(connectors=[dict(type=16,connection=1,modes=[dict(width=1080,height=2400)])]),
                dict(gpu_id_from_chip=650,gpu_submission=False),dict(passed=True,vendor_id=0x5143,gpu='Adreno 650',pixels_checked=64)]
        results=[dict(name=name,done=True,exit_code=0,timed_out=False,truncated=False,stdout=json.dumps(body))
            for name,body in zip(('drm-query','kgsl-query','vulkan-offscreen'),bodies)]
        return status,dict(profile='temporary-graphics-validation',planned_stages=3,state='complete',results=results)

    def test_expected_hardware_results(self):
        status,result=self.fixture();self.assertTrue(assess(status,result,3)['passed'])

    def test_timeout_truncation_and_software_vendor_fail(self):
        for change in ({'timed_out':True},{'truncated':True},{'done':False},
                       {'stdout':json.dumps(dict(passed=True,vendor_id=0,gpu='CPU 650',pixels_checked=64))}):
            status,result=self.fixture();result['results'][2].update(change)
            with self.subTest(change=change): self.assertFalse(assess(status,result,3)['passed'])

    def test_unexpected_stage_gate_or_block_inventory_rejected(self):
        status,result=self.fixture()
        with self.assertRaises(ValueError): assess(status,result,2)
        status['block_devices']=1
        with self.assertRaises(ValueError): assess(status,result,3)

    def test_auto_return_observer_never_posts_and_waits_past_complete_results(self):
        status,result=self.fixture();status['boot_id']='linux-boot';status['return_in_seconds']=0
        result['planned_stages']=2;result['results'][2]['done']=False;result['results'][2]['stdout']=''
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);(root/'artifacts/graphics-candidate').mkdir(parents=True)
            with patch.object(monitor_results,'ROOT',root), \
                 patch.object(sys,'argv',['monitor_results','--observe-auto-return','--serial','test','--seconds','5']), \
                 patch.object(monitor_results,'interfaces',side_effect=[[dict(ifIndex=84)],[]]), \
                 patch.object(monitor_results,'request',side_effect=[status,result]) as request, \
                 patch.object(monitor_results.subprocess,'run',side_effect=[
                     SimpleNamespace(returncode=1,stdout=''),
                     SimpleNamespace(returncode=0,stdout='1\nstopped\n24.0-20261107-NIGHTLY-apollon\nandroid-boot\n')]), \
                 patch.object(monitor_results.time,'sleep'),patch('builtins.print'):
                monitor_results.main()
            self.assertEqual([c.args[1] for c in request.call_args_list],['GET','GET'])
            report=json.loads((root/'artifacts/graphics-candidate/live-results-2.json').read_text())
            self.assertEqual(report['return_post_attempts'],0)
            self.assertTrue(report['samples'][0]['assessment']['passed'])
            self.assertEqual(report['android_return']['boot_completed'],'1')

    def test_offscreen_activity_is_rejected_in_query_only_observation(self):
        status,result=self.fixture();result['planned_stages']=2
        with self.assertRaises(ValueError): assess(status,result,2)
