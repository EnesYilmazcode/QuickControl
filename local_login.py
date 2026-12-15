"""Local saved logins. Secrets are DPAPI encrypted for the current Windows user.

Setup: uv run python local_login.py save carmen --username YOUR_OSU_USERNAME
The password is prompted without echo; it is never an MCP argument.
"""
from __future__ import annotations

import argparse
import ctypes
from ctypes import wintypes
import getpass
import json
import os
from pathlib import Path
import re

ORIGIN = 'https://webauth.service.ohio-state.edu'
VAULT = Path.home() / '.quickcontrol' / 'credentials'


class Blob(ctypes.Structure):
    _fields_ = [('size', wintypes.DWORD), ('data', ctypes.POINTER(ctypes.c_ubyte))]


def crypt(data: bytes, *, decrypt=False) -> bytes:
    if os.name != 'nt':
        raise RuntimeError('Saved logins require Windows DPAPI')
    buffer = ctypes.create_string_buffer(data)
    source = Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte)))
    output = Blob()
    dll = ctypes.WinDLL('crypt32', use_last_error=True)
    fn = dll.CryptUnprotectData if decrypt else dll.CryptProtectData
    fn.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p,
                   ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
    fn.restype = wintypes.BOOL
    if not fn(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(output)):
        raise RuntimeError('Windows could not unlock/save the local credential')
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    try:
        return ctypes.string_at(output.data, output.size)
    finally:
        ctypes.memset(output.data, 0, output.size)
        kernel.LocalFree(output.data)


def credential_path(profile):
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', profile):
        raise ValueError('Invalid saved-login profile name')
    return VAULT / (profile + '.dpapi')


def save(profile, username, password):
    if profile != 'carmen':
        raise ValueError('Only the carmen login is configured')
    if not username or not password:
        raise ValueError('Username and password must be nonempty')
    path = credential_path(profile)
    encrypted = crypt(json.dumps({'username': username, 'password': password}).encode('utf-8'))
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix('.tmp')
    temporary.write_bytes(encrypted)
    temporary.replace(path)


# Origin, form destination, unique fields, and masked password type are checked
# in the SAME browser task that fills/submits; no secrets enter action logs.
LOGIN_JS = r"""
(() => {
 const origin = __ORIGIN__;
 if (location.origin !== origin || !location.pathname.startsWith('/idp/'))
   throw Error('Unexpected login page');
 const find = (selector) => {
   const els = [...document.querySelectorAll(selector)].filter(e => {
     const r=e.getBoundingClientRect();
     return r.width>0 && r.height>0 && getComputedStyle(e).visibility!=='hidden' && !e.disabled;
   });
   if (els.length!==1) throw Error('Login fields are missing or ambiguous');
   return els[0];
 };
 const user=find('input[name="j_username"]');
 const pass=find('input[name="j_password"][type="password"]');
 const form=pass.form;
 if (!form || user.form!==form || new URL(form.action, location.href).origin!==origin ||
     form.method.toLowerCase()!=='post' || form.target && form.target!=='_self')
   throw Error('Unexpected login form destination');
 const buttons=[...form.querySelectorAll('button,input[type="submit"]')].filter(e =>
   (e.innerText || e.value || '').trim()==='Login' && !e.disabled);
 if (buttons.length!==1) throw Error('Login button is missing or ambiguous');
 const button=buttons[0];
 if (button.formAction && new URL(button.formAction, location.href).origin!==origin)
   throw Error('Unexpected submit destination');
 const credentials=__CREDENTIALS__;
 const set=Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set;
 for (const [field,value] of [[user,credentials.username],[pass,credentials.password]]) {
   if(location.origin!==origin) throw Error('Page changed');
   set.call(field,value);
   field.dispatchEvent(new Event('input',{bubbles:true}));
   field.dispatchEvent(new Event('change',{bubbles:true}));
   if(field.value!==value) throw Error('Field rejected input');
 }
 if (__SUBMIT__) {
   if (location.origin!==origin || new URL(form.action,location.href).origin!==origin)
     throw Error('Page changed');
   button.click();
 }
 return true;
})()
"""


def login_saved(page, profile='carmen', submit=True, checkpoint=lambda: None):
    if profile != 'carmen':
        raise ValueError('Only the carmen login is configured')
    checkpoint()
    path = credential_path(profile)
    if not path.exists():
        return 'No local credential. Run: uv run python local_login.py save carmen --username YOUR_OSU_USERNAME'
    # Check before decrypting, then check again atomically in the browser script.
    if page.eval('location.origin') != ORIGIN:
        return 'Stopped: open the OSU Web Login page from Carmen first. No credential was entered.'
    credentials = None
    script = None
    try:
        credentials = json.loads(crypt(path.read_bytes(), decrypt=True))
        script = LOGIN_JS.replace('__ORIGIN__', json.dumps(ORIGIN)).replace(
            '__SUBMIT__', json.dumps(bool(submit))).replace('__CREDENTIALS__', json.dumps(credentials))
        checkpoint()
        page.eval(script)
    except Exception:
        # Browser/transport exceptions can contain evaluated expressions. Do not
        # return their text or retry a possibly completed submission.
        return 'Saved login stopped or its result is uncertain. Check the page before trying again.'
    finally:
        credentials = script = None
    return ('Saved login submitted once. Use Observe to check the result; complete any MFA yourself.'
            if submit else 'Saved login filled. The login button has not been pressed.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['save', 'delete'])
    parser.add_argument('profile', choices=['carmen'])
    parser.add_argument('--username')
    args = parser.parse_args()
    if args.action == 'delete':
        credential_path(args.profile).unlink(missing_ok=True)
        print('Local credential deleted.')
    else:
        save(args.profile, args.username or input('OSU username: '), getpass.getpass('Password: '))
        print('Local credential saved with Windows user encryption.')


if __name__ == '__main__':
    main()
