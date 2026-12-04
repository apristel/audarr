"""Local profile artwork and bounded, encrypted peer avatar updates.

The database backup includes these small images. No peer can provide a URL or
filesystem path; remote profiles contain only a hash and a validated JPEG.
"""
import base64
import hashlib
import io
import re
from . import artwork, config, db

SIZE = 256
MAX_BYTES = 64 * 1024


def digest(bid=0):
    row = db.q1('SELECT digest FROM buddy_avatars WHERE buddy_id=?', (int(bid),))
    return row['digest'] if row else ''


def image(bid=0):
    row = db.q1('SELECT image FROM buddy_avatars WHERE buddy_id=?', (int(bid),))
    return bytes(row['image']) if row else None


def profile():
    version = digest()
    return {'name': str(config.get('host')['instance_name'])[:100], 'avatar_hash': version}


def preview(body):
    if bool(body.get('image')) == bool(body.get('url')):
        raise ValueError('Upload or paste an image, or enter one image URL.')
    if body.get('url'):
        raw = artwork.fetch_image(body['url'])
    else:
        value = body['image']
        if not isinstance(value, str) or len(value) > artwork.MAX_BYTES * 4 // 3 + 8:
            raise ValueError('Choose an image smaller than 8 MB.')
        try: raw = base64.b64decode(value, validate=True)
        except (ValueError, TypeError): raise ValueError('The uploaded image could not be read.') from None
    jpeg, size = artwork.normalize(raw)
    return {'image': 'data:image/jpeg;base64,' + base64.b64encode(jpeg).decode(), 'width': size[0], 'height': size[1]}


def save(body):
    from PIL import Image, ImageOps
    value = body.get('image')
    if not isinstance(value, str) or len(value) > MAX_BYTES * 4 // 3 + 8:
        raise ValueError('Choose and crop an avatar first.')
    try:
        raw = base64.b64decode(value, validate=True)
        with Image.open(io.BytesIO(raw)) as source:
            if source.format not in ('JPEG', 'PNG', 'WEBP') or max(source.size) > 1024:
                raise ValueError('Choose and crop an avatar first.')
            source.load()
            picture = ImageOps.fit(ImageOps.exif_transpose(source).convert('RGB'), (SIZE, SIZE))
            out = io.BytesIO(); picture.save(out, 'JPEG', quality=86, optimize=True)
            jpeg = out.getvalue()
    except (OSError, ValueError, Image.DecompressionBombError):
        raise ValueError('That avatar could not be read. Choose the image again.') from None
    if len(jpeg) > MAX_BYTES: raise ValueError('Choose a simpler avatar image.')
    version = hashlib.sha256(jpeg).hexdigest()
    db.x('INSERT INTO buddy_avatars(buddy_id,digest,image) VALUES(0,?,?) ON CONFLICT(buddy_id) DO UPDATE SET digest=excluded.digest,image=excluded.image', (version, jpeg))
    return profile()


def remove(bid=0):
    db.x('DELETE FROM buddy_avatars WHERE buddy_id=?', (int(bid),))
    return profile() if not bid else None


def packet():
    raw = image()
    return {'kind': 'profile', 'avatar_hash': hashlib.sha256(raw).hexdigest() if raw else '',
            'avatar': base64.b64encode(raw).decode() if raw else ''}


def receive(bid, body):
    from PIL import Image
    version, value = body.get('avatar_hash'), body.get('avatar')
    if version == '' and value == '':
        remove(bid); return
    if not isinstance(version, str) or not re.fullmatch('[0-9a-f]{64}', version):
        raise ValueError('Invalid buddy avatar revision')
    if not isinstance(value, str) or len(value) > MAX_BYTES * 4 // 3 + 8:
        raise ValueError('Invalid buddy avatar size')
    # Ignore an unchanged, already validated image without decoding it again.
    if digest(bid) == version: return
    try:
        raw = base64.b64decode(value, validate=True)
        if len(raw) > MAX_BYTES or hashlib.sha256(raw).hexdigest() != version: raise ValueError()
        with Image.open(io.BytesIO(raw)) as source:
            if source.format != 'JPEG' or source.size != (SIZE, SIZE) or source.getexif(): raise ValueError()
            source.verify()
    except (ValueError, OSError, Image.DecompressionBombError):
        raise ValueError('Invalid buddy avatar image') from None
    db.x('INSERT INTO buddy_avatars(buddy_id,digest,image) VALUES(?,?,?) ON CONFLICT(buddy_id) DO UPDATE SET digest=excluded.digest,image=excluded.image', (int(bid), version, raw))
