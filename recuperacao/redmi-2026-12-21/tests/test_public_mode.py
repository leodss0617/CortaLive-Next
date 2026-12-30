import unittest
from unittest.mock import patch
from publisher_local import ui_api,zernio_send
class PublicMode(unittest.TestCase):
    def options(self,flavor,levels):
        info={'privacyLevels':[{'value':p} for p in levels],
              'creator':{'canPostMore':True},'postingLimits':{'maxVideoDurationSec':600},
              'commercialContentTypes':[{'value':'none'}]}
        account={'platform':'tiktok','username':'clipesd.s.s','_id':'demo','metadata':{'apiFlavor':flavor}}
        with patch.object(zernio_send,'request',side_effect=[{'accounts':[account]},info]),patch.object(ui_api,'get_key',return_value='fixture'):
            return ui_api.options()
    def test_business_public(self):
        self.assertIs(self.options('business',['PUBLIC_TO_EVERYONE']).get('public_only_direct'),True)
    def test_other_conditions(self):
        for flavor,levels in [('developer',['PUBLIC_TO_EVERYONE']),('business',['PUBLIC_TO_EVERYONE','SELF_ONLY']),('business',[]),('unknown',['PUBLIC_TO_EVERYONE'])]:
            with self.subTest(flavor=flavor,levels=levels):
                self.assertIs(self.options(flavor,levels).get('public_only_direct'),False)
if __name__=='__main__': unittest.main()
