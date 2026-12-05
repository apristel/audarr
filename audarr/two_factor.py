"""Optional TOTP for the instance owner. Secrets never appear in public config."""
import base64
import copy
import hashlib
import hmac
import io
import re
import secrets
import struct
import time
import urllib.parse

from . import config


def _state():
    return config.get('host').get('_two_factor', {})


def enabled():
    return bool(_state().get('secret'))


def status():
    return {'enabled': enabled(), 'recovery_codes_remaining': len(_state().get('recovery', []))}


def revision():
    return _state().get('revision', '')


def _store(value):
    host = config.get('host')
    previous = host.get('_two_factor')
    host['_two_factor'] = value
    try:
        config.save()
    except Exception:
        if previous is None:
            host.pop('_two_factor', None)
        else:
            host['_two_factor'] = previous
        raise


def _cipher():
    from cryptography.fernet import Fernet
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(config.get('host')['session_secret'].encode()).digest()))


def _digest(value):
    return hmac.new(config.get('host')['session_secret'].encode(), value.encode(), hashlib.sha256).hexdigest()


def fingerprint():
    h = config.get('host')
    return _digest(h['username'] + '|' + h['password_hash'] + '|' + revision())


def totp(secret, step, digits=6):
    key = base64.b32decode(secret, casefold=True)
    digest = hmac.new(key, struct.pack('>Q', step), hashlib.sha1).digest()
    offset = digest[-1] & 15
    number = (struct.unpack('>I', digest[offset:offset+4])[0] & 0x7fffffff) % (10 ** digits)
    return str(number).zfill(digits)


def _match(secret, code, last=-1):
    if not isinstance(code, str) or not re.fullmatch(r'[0-9]{6}', code.strip()):
        return None
    step = int(time.time()) // 30
    for candidate in (step, step-1, step+1):
        if candidate > last and hmac.compare_digest(totp(secret, candidate), code.strip()):
            return candidate
    return None


def password(value):
    if not isinstance(value, str) or not config.check_password(value, config.get('host')['password_hash']):
        raise ValueError('Incorrect password or verification code.')


def _codes():
    codes = ['-'.join(re.findall('.{4}', secrets.token_hex(10).upper())) for _ in range(10)]
    return codes, [_digest(code.replace('-', '')) for code in codes]


def start(value):
    with config._lock:
        password(value)
        host = config.get('host')
        if enabled():
            raise ValueError('Two-factor authentication is already enabled.')
        if host['auth_method'] != 'forms' or not host['username']:
            raise ValueError('Save a username and password and select Login page authentication first.')
        secret = base64.b32encode(secrets.token_bytes(20)).decode()
        token = secrets.token_urlsafe(32)
        issuer = 'Audarr'
        instance = re.sub(r'[:\r\n]', ' ', str(host.get('instance_name') or '')).strip()[:60]
        if instance and instance != 'Audarr':
            issuer += ' - ' + instance
        label = issuer + ':' + host['username']
        uri = 'otpauth://totp/' + urllib.parse.quote(label, safe='') + '?' + urllib.parse.urlencode({
            'secret': secret, 'issuer': issuer, 'algorithm': 'SHA1', 'digits': 6, 'period': 30})
        import qrcode
        image = qrcode.make(uri)
        output = io.BytesIO()
        image.save(output, format='PNG')
        state = copy.deepcopy(_state())
        state['pending'] = {'secret': _cipher().encrypt(secret.encode()).decode(), 'token': _digest(token),
                            'expires': time.time()+600, 'fingerprint': fingerprint(), 'attempts': 0}
        _store(state)
        return {'setup_token': token, 'secret': secret, 'qr_image': 'data:image/png;base64,' + base64.b64encode(output.getvalue()).decode(),
                'expires_in': 600}


def confirm(token, code):
    with config._lock:
        state = copy.deepcopy(_state())
        pending = state.get('pending', {})
        if (enabled() or not isinstance(token, str) or not pending or pending['expires'] < time.time()
                or pending['attempts'] >= 5 or not hmac.compare_digest(pending['token'], _digest(token))
                or not hmac.compare_digest(pending['fingerprint'], fingerprint())):
            raise ValueError('Setup expired. Start again to get a new QR code.')
        secret = _cipher().decrypt(pending['secret'].encode()).decode()
        matched = _match(secret, code)
        if matched is None:
            pending['attempts'] += 1
            _store(state)
            raise ValueError('Incorrect verification code. Check the six digits and your phone’s time.')
        codes, hashes = _codes()
        host = config.get('host')
        old_required = host['auth_required']
        host['auth_required'] = 'enabled'
        try:
            _store({'secret': pending['secret'], 'recovery': hashes, 'last_step': matched, 'revision': secrets.token_hex(16)})
        except Exception:
            host['auth_required'] = old_required
            raise
        return codes


def cancel(token):
    with config._lock:
        state = copy.deepcopy(_state())
        if isinstance(token, str) and hmac.compare_digest(state.get('pending', {}).get('token', ''), _digest(token)):
            state.pop('pending', None)
            _store(state)


def verify(code):
    """Consume a TOTP time step or recovery code under the config lock (also across HTTP threads)."""
    with config._lock:
        state = copy.deepcopy(_state())
        if not enabled() or not isinstance(code, str):
            return False
        normalized = re.sub(r'[\s-]', '', code).upper()
        if re.fullmatch(r'[0-9A-F]{20}', normalized):
            digest = _digest(normalized)
            match = next((item for item in state.get('recovery', []) if hmac.compare_digest(item, digest)), None)
            if not match:
                return False
            state['recovery'].remove(match)
        else:
            secret = _cipher().decrypt(state['secret'].encode()).decode()
            matched = _match(secret, code, state.get('last_step', -1))
            if matched is None:
                return False
            state['last_step'] = matched
        _store(state)
        return True


def manage(action, current_password, code):
    with config._lock:
        password(current_password)
        if not verify(code):
            raise ValueError('Incorrect password or verification code. Each code can be used only once.')
        if action == 'disable':
            _store({'revision': secrets.token_hex(16)})
            return {}
        codes, hashes = _codes()
        state = copy.deepcopy(_state())
        state.update(recovery=hashes, revision=secrets.token_hex(16))
        _store(state)
        return {'recovery_codes': codes}
