import sys
from pathlib import Path
import unittest
import json
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'graphics'))
import monitor_kms
import test_graphics_results

class KmsResults(unittest.TestCase):
    def test_short_display_requires_verified_restore(self):
        status,g=test_graphics_results.ResultTests().fixture()
        body=dict(profile='short-display',passed=True,test_only_passed=True,display_changed=True,
                  restored=True,active_seen=True,crtc_id=184,plane_id=80,events=[0,0,0,0,0,-1,-1])
        monitor_kms.MODE='display'
        self.addCleanup(setattr,monitor_kms,'MODE','test-only')
        for override in ({},dict(active_seen=False),dict(plane_id=58),dict(events=[0,0,0,0,22,0,0])):
            g['results'][2].update(name='kms-colour-bars',stdout=json.dumps(dict(body,**override)))
            self.assertEqual(monitor_kms.assess(status,g,3)['passed'],not override)

        for count,flips,expected in [(3,[0]*4,True),(2,[0]*4,False),(3,[0,0,22,-1],False),(3,[],False)]:
            g['results'][2]['stdout']=json.dumps(dict(body,holds_5s=count,flips=flips))
            self.assertEqual(monitor_kms.assess(status,g,3)['passed'],expected)

    def test_g3(self):
        b=dict(g3=True,profile='short-display',gpu650=True,vendor=0x5143,rendered=240,presented=240,
               flip_error=0,vk_error=0,elapsed_ms=11970,max_gap_ms=73)
        self.assertTrue(monitor_kms.valid_g3(b))
        for k,v in dict(gpu650=False,vendor=0,presented=239,rendered=0,flip_error=22,
                        vk_error=-4,elapsed_ms=1000,max_gap_ms=501).items():
            self.assertFalse(monitor_kms.valid_g3(dict(b,**{k:v})))

    def test_scan_requires_eligible_success_and_clean_restore(self):
        rejected=[75,1,-1,0,0,0,-1,22,-1,0,1,1,0,0,1]
        accepted=[90,0,-1,0,0,0,0,0,0,0,0,0,0,0,0]
        body=dict(scan=[58,2,4,0],planes=[rejected,accepted],plane_id=90,restored=False)
        self.assertTrue(monitor_kms.scan_valid(body))
        for index,value in [(0,58),(0,75),(1,2),(2,0),(7,22),(9,22),(14,1)]:
            row=accepted.copy()
            row[index]=value
            self.assertFalse(monitor_kms.scan_valid(dict(body,planes=[rejected,row],plane_id=row[0])))

    def test_test_only_cannot_report_a_real_commit(self):
        status,g=test_graphics_results.ResultTests().fixture();g['results'][2].update(name='kms-colour-bars',stdout=json.dumps(dict(passed=True,test_only_passed=True,display_changed=False,restored=False)))
        monitor_kms.MODE='test-only';self.assertTrue(monitor_kms.assess(status,g,3)['passed'])
        g['results'][2]['stdout']=json.dumps(dict(passed=True,test_only_passed=True,display_changed=True,restored=True))
        self.assertFalse(monitor_kms.assess(status,g,3)['passed'])
        monitor_kms.MODE='display';self.assertTrue(monitor_kms.assess(status,g,3)['passed'])
        g['results'][2]['stdout']=json.dumps(dict(passed=True,test_only_passed=True,display_changed=True,restored=False))
        self.assertFalse(monitor_kms.assess(status,g,3)['passed'])
        monitor_kms.MODE='test-only'
