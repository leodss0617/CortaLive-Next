import unittest
from unittest.mock import patch
import io
from probe import request

class TestProbe(unittest.TestCase):
    @patch("urllib.request.urlopen")
    def test_creator(self, urlopen):
        urlopen.return_value.__enter__.return_value = io.BytesIO(b'{"error":{"code":"ok"},"data":{"creator_nickname":"Teste"}}')
        self.assertEqual(request("creator", "fake")["creator_nickname"], "Teste")
        req = urlopen.call_args.args[0]
        self.assertTrue(req.full_url.endswith("creator_info/query/"))
        self.assertEqual(req.data, b'{}')
    @patch("urllib.request.urlopen")
    def test_invalid(self, urlopen):
        for action, token, ident in [("publish","fake",None),("creator","",None),("status","fake",None)]:
            with self.assertRaises(ValueError):
                request(action,token,ident)
        urlopen.assert_not_called()
    @patch("urllib.request.urlopen")
    def test_error(self, urlopen):
        urlopen.return_value.__enter__.return_value = io.BytesIO(b'{"error":{"code":"scope_not_authorized"}}')
        with self.assertRaises(RuntimeError):
            request("creator","fake")

if __name__ == "__main__":
    unittest.main()
