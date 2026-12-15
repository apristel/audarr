"""User-chosen album covers: bounded image previews and atomic, persistent overrides."""
import base64
import hashlib
import http.client
import io
import ipaddress
import json
import os
import re
import secrets
import socket
import ssl
import tempfile
import time
import urllib.parse
from . import config,db

MAX_BYTES=8*1024*1024
MAX_PIXELS=25_000_000

def album(identity):
    row=db.q1('SELECT id,mbid FROM albums WHERE id=?',(int(identity),))
    if not row:raise ValueError('Album not found')
    return row

def path(row):
    key=str(int(row['id']))+'-'+hashlib.sha256(row['mbid'].encode()).hexdigest()[:16]+'.jpg'
    return config.path('Artwork','Albums',key)

def revision():
    return (db.q1('SELECT MAX(artwork_version) version FROM albums') or {}).get('version') or 0

def fetch_image(url):
    deadline=time.monotonic()+30
    for _ in range(4):
        parsed=urllib.parse.urlsplit(str(url).strip())
        if parsed.scheme not in ('https','http') or not parsed.hostname or parsed.username or parsed.password:
            raise ValueError('Paste a public HTTP or HTTPS image address, without login credentials.')
        port=parsed.port or (443 if parsed.scheme=='https' else 80)
        if port not in (80,443):raise ValueError('Use an image address on standard HTTP or HTTPS ports.')
        try:
            addresses=socket.getaddrinfo(parsed.hostname,port,type=socket.SOCK_STREAM)
            ips=[address[4][0] for address in addresses]
            if not ips or any(not ipaddress.ip_address(ip).is_global for ip in ips):
                raise ValueError('Use a public image address. Local and private network addresses are not supported.')
            connection=http.client.HTTPConnection(parsed.hostname,port,timeout=10)
            # Pin the validated address; do not resolve again or use proxy credentials.
            connection.sock=socket.create_connection((ips[0],port),timeout=min(10,max(.1,deadline-time.monotonic())))
            if parsed.scheme=='https':connection.sock=ssl.create_default_context().wrap_socket(connection.sock,server_hostname=parsed.hostname)
            try:
                connection.request('GET',urllib.parse.urlunsplit(('', '',parsed.path or '/',parsed.query,'')),headers={'User-Agent':'Audarr artwork','Accept':'image/jpeg,image/png,image/webp'})
                response=connection.getresponse()
                if response.status in (301,302,303,307,308):
                    location=response.getheader('Location')
                    if not location:raise ValueError('The image address redirected without a destination.')
                    url=urllib.parse.urljoin(url,location);continue
                if response.status!=200:raise ValueError('The image server returned HTTP '+str(response.status)+'. Try another image address or upload the file.')
                length=response.getheader('Content-Length')
                if length and int(length)>MAX_BYTES:raise ValueError('Choose an image smaller than 8 MB.')
                chunks=[];total=0
                while True:
                    remaining=deadline-time.monotonic()
                    if remaining<=0:raise ValueError('The image server took too long. Upload the image file instead.')
                    chunk=response.read1(min(65536,MAX_BYTES+1-total))
                    if not chunk:break
                    chunks.append(chunk);total+=len(chunk)
                    if total>MAX_BYTES:raise ValueError('Choose an image smaller than 8 MB.')
                return b''.join(chunks)
            finally:connection.close()
        except (OSError,http.client.HTTPException) as error:
            raise ValueError('Could not read that image address. Try another address or upload the image file.') from error
    raise ValueError('The image address redirected too many times. Upload the image file instead.')

def normalize(raw):
    from PIL import Image,ImageOps,UnidentifiedImageError
    if not raw or len(raw)>MAX_BYTES:raise ValueError('Choose an image smaller than 8 MB.')
    try:
        with Image.open(io.BytesIO(raw)) as source:
            if source.format not in ('JPEG','PNG','WEBP'):raise ValueError('Choose a JPEG, PNG or WebP image.')
            if source.width*source.height>MAX_PIXELS or max(source.size)>12000:raise ValueError('Choose an image with at most 25 megapixels and sides below 12000 pixels.')
            source.load();image=ImageOps.exif_transpose(source).convert('RGB');image.thumbnail((1600,1600),Image.Resampling.LANCZOS)
        for bound in (1600,1200,900,600):
            image.thumbnail((bound,bound),Image.Resampling.LANCZOS)
            output=io.BytesIO();image.save(output,format='JPEG',quality=90,optimize=True)
            if output.tell()<850000:return output.getvalue(),image.size
        raise ValueError('Choose a smaller image.')
    except (UnidentifiedImageError,OSError,Image.DecompressionBombError) as error:
        raise ValueError('That file is not a readable JPEG, PNG or WebP image. If using a URL, copy the image address rather than the web page address.') from error

def prepare(identity,body,kind='album'):
    row=album(identity) if kind=='album' else artist(identity)
    if bool(body.get('image'))==bool(body.get('url')):raise ValueError('Choose an image file or paste one image URL.')
    if body.get('url'):raw=fetch_image(body['url'])
    else:
        data=body['image']
        if not isinstance(data,str) or len(data)>MAX_BYTES*4//3+8:raise ValueError('Choose an image smaller than 8 MB.')
        try:raw=base64.b64decode(data,validate=True)
        except (ValueError,TypeError):raise ValueError('The uploaded image could not be read.') from None
    jpeg,(width,height)=normalize(raw)
    folder=config.path('Artwork','Pending');os.makedirs(folder,exist_ok=True)
    for name in os.listdir(folder):
        candidate=os.path.join(folder,name)
        if re.fullmatch(r'[0-9a-f]{32}\.(jpg|json)',name) and os.path.getmtime(candidate)<time.time()-86400:
            try:os.unlink(candidate)
            except OSError:pass
    token=secrets.token_hex(16)
    with open(os.path.join(folder,token+'.jpg'),'wb') as stream:stream.write(jpeg)
    with open(os.path.join(folder,token+'.json'),'w',encoding='utf-8') as stream:json.dump({'id':row['id'],'mbid':row['mbid'],'created':time.time(),'kind':kind},stream)
    return {'preview':token,'image':'data:image/jpeg;base64,'+base64.b64encode(jpeg).decode(),'width':width,'height':height}

def save(identity,token):
    row=album(identity)
    if not isinstance(token,str) or not re.fullmatch(r'[0-9a-f]{32}',token):raise ValueError('Preview the image before saving it.')
    source=config.path('Artwork','Pending',token+'.jpg');record=config.path('Artwork','Pending',token+'.json')
    try:
        with open(record,encoding='utf-8') as stream:info=json.load(stream)
        if info.get('kind','album')!='album' or info['id']!=row['id'] or info['mbid']!=row['mbid'] or time.time()-info['created']>3600:raise ValueError()
        if not os.path.isfile(source):raise ValueError()
    except (OSError,ValueError,KeyError,TypeError):raise ValueError('That preview expired or belongs to another album. Preview the image again.') from None
    destination=path(row);os.makedirs(os.path.dirname(destination),exist_ok=True)
    from .time_machine import Operation
    with Operation('Change album artwork',album_id=row['id']) as history:
        with history.change('cover',destination,album_id=row['id'],replacement=source):os.replace(source,destination)
    os.unlink(record)
    changed=int(time.time()*1000);db.update('albums',row['id'],{'artwork_version':changed})
    return {'ok':True,'artwork_version':changed,'url':'/api/v1/mediacover/album/'+str(row['id'])+'?v='+str(changed)}


def artist(identity):
    row=db.q1('SELECT id,mbid FROM artists WHERE id=?',(int(identity),))
    if not row:raise ValueError('Artist not found')
    return row

def artist_path(row):
    key=str(int(row['id']))+'-'+hashlib.sha256(row['mbid'].encode()).hexdigest()[:16]+'.jpg'
    return config.path('Artwork','Artists',key)

def save_artist(identity,token):
    row=artist(identity)
    if not isinstance(token,str) or not re.fullmatch(r'[0-9a-f]{32}',token):raise ValueError('Preview the image before saving it.')
    source=config.path('Artwork','Pending',token+'.jpg');record=config.path('Artwork','Pending',token+'.json')
    try:
        with open(record,encoding='utf-8') as stream:info=json.load(stream)
        if info.get('kind')!='artist' or info['id']!=row['id'] or info['mbid']!=row['mbid'] or time.time()-info['created']>3600 or not os.path.isfile(source):raise ValueError()
    except (OSError,ValueError,KeyError,TypeError):raise ValueError('That preview expired or belongs to another artist. Preview the image again.') from None
    destination=artist_path(row);os.makedirs(os.path.dirname(destination),exist_ok=True)
    os.replace(source,destination);os.unlink(record)
    return {'ok':True,'artwork_version':int(time.time()*1000)}
