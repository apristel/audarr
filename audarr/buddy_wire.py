"""End-to-end buddy envelopes. Relay credentials never derive the content key.

An invite authenticates the initial exchange; each installation keeps its own X25519
private key. Approval pins the other public key. Direction-specific HKDF keys and
AES-GCM bind every envelope to this room, sender and protocol version.
"""
import base64
import hashlib
import json
import os
import time

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

MAX_PACKET = 2 * 1024 * 1024


def encode(raw):
    return base64.urlsafe_b64encode(raw).decode().rstrip('=')


def decode(text, length=None):
    if not isinstance(text, str) or len(text) > MAX_PACKET:
        raise ValueError('invalid encoded value')
    raw = base64.b64decode(text + '=' * (-len(text) % 4), altchars=b'-_', validate=True)
    if length is not None and len(raw) != length:
        raise ValueError('invalid key length')
    return raw


def keypair():
    private = X25519PrivateKey.generate()
    return (encode(private.private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw,
                                         serialization.NoEncryption())),
            encode(private.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)))


def public(private):
    return encode(X25519PrivateKey.from_private_bytes(decode(private, 32)).public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw))


def fingerprint(private, peer_public):
    keys = sorted([public(private), peer_public])
    value = hashlib.sha256('|'.join(keys).encode()).hexdigest()[:24].upper()
    return ' '.join(value[i:i + 4] for i in range(0, 24, 4))


def _key(buddy, sender, pairing):
    if pairing:
        raw = decode(buddy['invite_secret'], 32)
    else:
        raw = X25519PrivateKey.from_private_bytes(decode(buddy['private_key'], 32)).exchange(
            X25519PublicKey.from_public_bytes(decode(buddy['peer_public'], 32)))
    context = ('audarr-buddies-v1|%s|%s|%s' % (buddy['room'], sender, 'pair' if pairing else 'data')).encode()
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=hashlib.sha256(buddy['room'].encode()).digest(),
                info=context).derive(raw), context


def seal(buddy, body, pairing=False):
    key, context = _key(buddy, buddy['role'], pairing)
    nonce = os.urandom(12)
    raw = json.dumps({'sent': time.time(), 'body': body}, separators=(',', ':')).encode()
    encrypted = (b'P' if pairing else b'D') + nonce + AESGCM(key).encrypt(nonce, raw, context)
    if len(encrypted) > MAX_PACKET:
        raise ValueError('buddy message is too large')
    return encrypted


def unseal(buddy, packet):
    if not isinstance(packet, bytes) or not 30 <= len(packet) <= MAX_PACKET or packet[:1] not in (b'P', b'D'):
        raise ValueError('invalid buddy envelope')
    pairing = packet[:1] == b'P'
    key, context = _key(buddy, 1 - buddy['role'], pairing)
    raw = AESGCM(key).decrypt(packet[1:13], packet[13:], context)
    message = json.loads(raw)
    if not isinstance(message, dict) or abs(time.time() - float(message['sent'])) > 300:
        raise ValueError('expired buddy envelope; check the server clock')
    if not isinstance(message.get('body'), dict):
        raise ValueError('invalid buddy message')
    return message['body'], pairing
