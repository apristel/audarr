import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from audarr import config, db, soulseek, upgrades
from audarr.__main__ import seed
from audarr.search_pacing import SearchPacer
from audarr.util import HttpError


class Pacing(unittest.TestCase):
    def setUp(self):
        self.now = 0
        self.pacer = SearchPacer(lambda:self.now)
        def wait(seconds):
            self.now += seconds
        self.enterContext(patch.object(self.pacer.condition,'wait',side_effect=wait))

    def test_even_spacing_and_live_rate(self):
        calls = []
        for rate in [8,8,8,4]:
            self.pacer.submit(lambda:calls.append(self.now),lambda:True,lambda:rate)
        self.assertEqual(calls,[0,7.5,15,30])

    def test_retry_after_and_disconnect_resume(self):
        calls = []
        def send():
            calls.append(self.now)
            if len(calls)==1:
                raise HttpError('slow down',429,'15')
            if len(calls)==2:
                raise HttpError('currently: Disconnected',500)
            return 'ok'
        def online():
            self.assertIn('paused',self.pacer.message())
            return self.now>=75
        self.assertEqual(self.pacer.submit(send,online,lambda:8),'ok')
        self.assertEqual(calls,[0,15,75])
        self.assertFalse(self.pacer.pending)

    def test_errors_release_queue(self):
        with self.assertRaises(HttpError):
            self.pacer.submit(lambda:(_ for _ in ()).throw(HttpError('denied',403)),lambda:True,lambda:8)
        self.assertFalse(self.pacer.pending)


class UpgradeCheck(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        config.CONFIG_DIR=tmp.name
        config.load()
        db.init(config.path('audarr.db'))
        self.addCleanup(self.close)
        seed()
        self.a=db.insert('artists',dict(mbid='artist',name='Artist',path=tmp.name,quality_profile_id=1))
        self.al=db.insert('albums',dict(artist_id=self.a,title='Album',mbid='album',last_search=db.now()))
        self.ts=[]
        for i,q in enumerate(['mp3-128','flac',None]):
            p=Path(tmp.name)/str(i)
            p.write_bytes(b'test')
            fid=db.insert('track_files',dict(artist_id=self.a,album_id=self.al,path=str(p),quality=q)) if q else None
            self.ts.append(db.insert('tracks',dict(title='Song '+str(i),number=i+1,album_id=self.al,track_file_id=fid)))
        self.enterContext(patch.object(upgrades.indexers,'enabled',return_value=[{'kind':'newznab'}]))
        self.enterContext(patch.object(soulseek,'settings',return_value={'enabled':True}))
        config.get('search')['source_priority']=['soulseek','torrent','usenet']

    def close(self):
        db.conn().close()
        db._local.c=None

    def test_artist_and_album_scope(self):
        for kind,ident in [('artist',self.a),('album',self.al)]:
            result=upgrades.plan(dict(kind=kind,ids=[ident]))
            self.assertEqual(result['sources'],['soulseek','usenet'])
            self.assertEqual([t['id'] for t in result['albums'][0]['tracks']],self.ts[:1])
            self.assertFalse(upgrades.plan(dict(kind=kind,ids=[ident+10]))['albums'])

    def test_profile_and_review(self):
        body=dict(source='usenet',album_id=self.al,tracks=self.ts)
        result=dict(releases=[dict(title='Example',quality='flac',approved=True)])
        with patch.object(upgrades.search,'search_album',return_value=result) as lookup, patch.object(upgrades.search,'grab') as grab:
            offer=upgrades.find(body)
            lookup.assert_called_once_with(self.al,interactive=True,_source='usenet',_review=True)
            grab.assert_not_called()
            self.assertEqual([t['id'] for t in offer['tracks']],self.ts[:1])
            data=dict(key=offer['key'],tracks=self.ts[:1])
            upgrades.approve(data)
            self.assertEqual(grab.call_args.kwargs['track_ids'],self.ts[:1])
            self.assertTrue(grab.call_args.kwargs['upgrade_only'])
            with self.assertRaises(ValueError):upgrades.approve(data)

    def test_changed_file_is_not_replaced(self):
        offer=dict(title='Example',quality_id='flac',suggested=True,token='private')
        with patch.object(soulseek,'find_sources',return_value=dict(candidates=[offer])),patch.object(soulseek,'queue_batch') as queue:
            result=upgrades.find(dict(source='soulseek',album_id=self.al,tracks=self.ts[:1]))
            self.assertNotIn('token',result)
            db.x("UPDATE track_files SET quality='flac'")
            with self.assertRaises(ValueError):upgrades.approve(dict(key=result['key'],tracks=self.ts[:1]))
            queue.assert_not_called()

    def test_no_match_and_disabled_upgrades(self):
        with patch.object(soulseek,'find_sources',return_value=dict(candidates=[])):
            self.assertEqual(upgrades.find(dict(source='soulseek',album_id=self.al,tracks=self.ts[:1])),{})
        db.x('UPDATE quality_profiles SET upgrade_allowed=0')
        self.assertFalse(upgrades.plan(dict(kind='artist',ids=[self.a]))['albums'])
