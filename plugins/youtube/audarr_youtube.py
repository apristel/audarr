"""Audarr download provider protocol v1. No Google API, OAuth, cookies or account login."""
import contextlib
import json
import os
import re
import shutil
import sys
from urllib.parse import parse_qs, urlsplit


def video_url(raw):
    if not isinstance(raw,str) or len(raw)>2048:
        raise ValueError('Paste a YouTube video URL')
    parsed=urlsplit(raw.strip())
    if parsed.scheme!='https' or parsed.username or parsed.password or parsed.port not in (None,443):
        raise ValueError('Use an HTTPS YouTube video URL')
    host=(parsed.hostname or '').lower()
    if host=='youtu.be':
        video=parsed.path.strip('/')
    elif host in ('youtube.com','www.youtube.com','music.youtube.com','m.youtube.com'):
        if parsed.path=='/watch':
            video=(parse_qs(parsed.query).get('v') or [''])[0]
        elif re.fullmatch(r'/(?:shorts|embed)/[^/]+',parsed.path):
            video=parsed.path.rsplit('/',1)[-1]
        else:
            video=''
    else:
        raise ValueError('Only YouTube video URLs are supported')
    if not re.fullmatch(r'[A-Za-z0-9_-]{11}',video):
        raise ValueError('Choose a single video, not a channel or playlist URL')
    return 'https://www.youtube.com/watch?v='+video


def run(request):
    if not isinstance(request,dict) or request.get('protocol')!=1:
        raise ValueError('Unsupported Audarr plugin protocol')
    action=request.get('action')
    if action not in ('inspect','download','search'):
        raise ValueError('Unknown provider action')
    url=video_url(request.get('url')) if action!='search' else None
    from yt_dlp import YoutubeDL
    options={'quiet':True,'no_warnings':True,'noplaylist':True,'ignoreconfig':True,
             'socket_timeout':20,'retries':3,'fragment_retries':3,'cachedir':False,
             'format':'bestaudio[ext=m4a]/bestaudio','max_filesize':512*1024*1024,
             'extractor_args':{'youtube':{'skip':['translated_subs']}},
             'extractor_retries':2}
    if action=='search':
        query=request.get('query')
        if not isinstance(query,str) or not 1<=len(query.strip())<=300:
            raise ValueError('Supply an artist and song name (up to 300 characters)')
        options.update(extract_flat=True,noplaylist=False)
        with YoutubeDL(options) as ydl:
            found=ydl.extract_info('ytsearch3:'+query.strip(),download=False)
        candidates=[]
        for row in (found.get('entries') or [])[:3]:
            if not re.fullmatch(r'[A-Za-z0-9_-]{11}',str(row.get('id') or '')) or _filter(row):continue
            candidates.append({'url':'https://www.youtube.com/watch?v='+row['id'],
                               'title':row.get('title') or '', 'artist':row.get('channel') or row.get('uploader') or '',
                               'duration':row.get('duration')})
        return {'protocol':1,'candidates':candidates}
    if action=='inspect':
        with YoutubeDL(options) as ydl:
            info=ydl.extract_info(url,download=False)
        _check(info)
        return {'protocol':1,'url':url,'title':info.get('title') or 'YouTube audio',
                'artist':info.get('artist') or info.get('uploader') or '',
                'duration':info.get('duration'),'format':'Original AAC/Opus audio (lossy)'}
    if not shutil.which('ffmpeg'):
        raise ValueError('The plugin needs FFmpeg on its PATH')
    folder=request.get('output_dir')
    if not isinstance(folder,str) or not os.path.isabs(folder) or not os.path.isdir(folder):
        raise ValueError('Audarr must supply an existing absolute output directory')
    options.update(outtmpl=os.path.join(folder,'audio.%(ext)s'),
                   postprocessors=[{'key':'FFmpegExtractAudio','preferredcodec':'best'},
                                   {'key':'FFmpegMetadata','add_metadata':True}],
                   match_filter=lambda info,**kwargs: _filter(info),
                   progress_hooks=[_limit])
    with YoutubeDL(options) as ydl:
        info=ydl.extract_info(url,download=True)
    _check(info)
    audio=[f for f in os.listdir(folder) if f.lower().endswith(('.m4a','.opus','.ogg','.mp3','.aac'))]
    if len(audio)!=1:
        raise ValueError('No single finished audio file was produced')
    return {'protocol':1,'files':audio,'title':info.get('track') or info.get('title'),
            'artist':info.get('artist') or info.get('uploader'),
            'artists':info.get('artists') or [info.get('artist') or info.get('uploader') or ''],
            'duration':info.get('duration'),'album':info.get('album'),'url':url}


def _check(info):
    if not isinstance(info,dict) or info.get('_type') in ('playlist','multi_video'):
        raise ValueError('Choose a single music video')
    reason=_filter(info)
    if reason:
        raise ValueError(reason)


def _filter(info):
    if info.get('is_live') or info.get('live_status') in ('is_live','is_upcoming'):
        return 'Live streams and upcoming videos are not supported'
    if (info.get('duration') or 0)>7200:
        return 'Choose a video shorter than two hours'
    return None


def _limit(progress):
    if (progress.get('downloaded_bytes') or 0)>512*1024*1024:
        raise ValueError('Audio exceeded the 512 MB download limit')


def main():
    try:
        raw=sys.stdin.buffer.read(65537)
        if len(raw)>65536:
            raise ValueError('Request too large')
        request=json.loads(raw)
        # Keep protocol output separate from downloader/postprocessor logs.
        with contextlib.redirect_stdout(sys.stderr):
            response=run(request)
        code=0
    except Exception as error:
        response={'protocol':1,'error':str(error)[:500]}
        code=1
    print(json.dumps(response,ensure_ascii=True))
    return code


if __name__=='__main__':
    raise SystemExit(main())
