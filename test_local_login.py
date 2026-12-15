"""Saved-login encryption, origin guards, and error redaction."""
import json
import os
import shutil
import subprocess
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import local_login as login
import qc_browser


class LoginTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which('node'), 'Node required for browser JS regression')
    def test_password_observation_is_redacted(self):
        script = "global.window={};\n" + qc_browser.LIB + r''';
const field={tagName:'INPUT',type:'password',value:'synthetic-secret',
 getAttribute:n=>n==='aria-label'?'Password':null, querySelector:()=>null};
const info=window.__qcLib.info(field);
if(info.value!=='[redacted]' || JSON.stringify(info).includes('synthetic-secret')) process.exit(1);
field.value='';
if(window.__qcLib.info(field).value!=='') process.exit(2);
'''
        subprocess.run(['node', '-'], input=script, text=True, check=True, capture_output=True)

    @unittest.skipUnless(shutil.which('node'), 'Node required for browser JS regression')
    def test_login_script_rejects_changed_origin(self):
        script = login.LOGIN_JS.replace('__ORIGIN__', json.dumps(login.ORIGIN)).replace(
            '__SUBMIT__', 'true').replace('__CREDENTIALS__', '{}')
        harness = "global.location={origin:'https://example.org',pathname:'/idp/'};\n"
        harness += 'try { ' + script + '; process.exit(1); } catch(e) { '
        harness += "if(e.message!=='Unexpected login page') process.exit(2); }"
        subprocess.run(['node', '-'], input=harness, text=True, check=True, capture_output=True)

    def test_profile_cannot_traverse(self):
        for name in ('../carmen', '', 'a/b', 'a\\b'):
            with self.assertRaises(ValueError):
                login.credential_path(name)

    @unittest.skipUnless(os.name == 'nt', 'DPAPI requires Windows')
    def test_real_dpapi_roundtrip(self):
        secret = b'synthetic password for local test'
        blob = login.crypt(secret)
        self.assertNotIn(secret, blob)
        self.assertEqual(login.crypt(blob, decrypt=True), secret)

    def test_wrong_origin_never_decrypts(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(login, 'VAULT', Path(folder)):
            login.credential_path('carmen').write_bytes(b'ciphertext')
            page = Mock()
            page.eval.return_value = 'https://webauth.service.ohio-state.edu.evil.example'
            with patch.object(login, 'crypt') as decrypt:
                self.assertIn('Stopped', login.login_saved(page))
                decrypt.assert_not_called()

    def test_failure_redacts_exception_and_never_retries(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(login, 'VAULT', Path(folder)):
            login.credential_path('carmen').write_bytes(b'ciphertext')
            page = Mock()
            page.eval.side_effect = [login.ORIGIN, RuntimeError('synthetic-secret')]
            with patch.object(login, 'crypt', return_value=json.dumps(
                    {'username': 'test', 'password': 'synthetic-secret'}).encode()):
                result = login.login_saved(page)
            self.assertNotIn('synthetic-secret', result)
            self.assertIn('uncertain', result)
            self.assertEqual(page.eval.call_count, 2)


if __name__ == '__main__':
    unittest.main()
