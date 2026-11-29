import unittest
from unittest.mock import patch
from core import engine


class PostGeminiTitleApiTests(unittest.TestCase):
    def test_local_derivation_route_is_authenticated_and_dispatches_explicit_approval(self):
        class Handler(engine.Handler):
            def __init__(self, authenticated=True):
                self.client_address=('127.0.0.1',1234)
                self.headers={'Origin':'http://127.0.0.1:8766',
                              'Host':'127.0.0.1:8766',
                              'X-CortaLive-Publisher':'1'}
                self.authenticated=authenticated
            def auth(self):return self.authenticated
            def out(self,status,payload):return status,payload

        body={'original_digest':'a'*64,'approved_title':'Título confirmado','approved':True}
        draft={'original_digest':'a'*64,'approved_title':'Título confirmado',
               'derived_title':'Título confirmado','state':'DRAFT','publishable':False}
        with patch('publisher_local.ui_api.available',return_value=True):
            with patch('publisher_local.ui_api.derive_local_title',return_value=draft) as derive:
                allowed=Handler().publisher_request('/api/publisher/'+'b'*32+'/derive-title',body)
                denied=Handler(False).publisher_request('/api/publisher/'+'b'*32+'/derive-title',body)
        self.assertEqual(allowed,(201,draft))
        self.assertEqual(denied,(403,{'error':'Publisher disponível somente no motor local'}))
        derive.assert_called_once_with('b'*32,body)


if __name__=='__main__':unittest.main()
