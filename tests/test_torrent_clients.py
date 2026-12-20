import unittest
from unittest.mock import patch
from audarr import clients
from audarr.util import HttpError


class TorrentClients(unittest.TestCase):
    def client(self,kind):
        return clients.make({'settings':{},'kind':kind})

    def test_transmission_duplicate_never_adopted(self):
        client=self.client('transmission')
        with patch.object(client,'call',return_value={'torrent-duplicate':{'hashString':'old'}}):
            with self.assertRaises(HttpError):client.add(b'd4:infodee','album','music')

    def test_transmission_finished_path_and_stop(self):
        client=self.client('transmission')
        row=dict(hashString='hash',name='Album',status=6,totalSize=120,leftUntilDone=0,
                 downloadDir='/spool',percentDone=1,error=0)
        with patch.object(client,'call',return_value={'torrents':[row]}) as rpc:
            self.assertEqual(client.status(['hash'])['hash']['path'],'/spool/Album')
            rpc.assert_called_with('torrent-stop',ids=['hash'])
            row['name']='..'
            with self.assertRaises(HttpError):client.status(['hash'])

    def test_deluge_filters_unrelated_jobs(self):
        client=self.client('deluge')
        client.connected=True
        row=dict(state='Seeding',is_finished=True,total_wanted=99,total_done=99,save_path='/spool',name='Album')
        with patch.object(client,'call',return_value={'hash':row,'other':row}) as rpc:
            status=client.status(['hash'])
            self.assertEqual(set(status),{'hash'})
            self.assertEqual(status['hash']['state'],'completed')
            rpc.assert_called_with('core.pause_torrent',['hash'])

    def test_rtorrent_waits_for_magnet_metadata(self):
        client=self.client('rtorrent')
        with patch.object(client,'call',return_value=[['HASH',1,1,0,0,'/tmp/meta',1,0]]) as rpc:
            self.assertEqual(client.status(['HASH'])['HASH']['state'],'processing')
            self.assertEqual(rpc.call_count,1)
            client.remove('HASH')
            rpc.assert_called_with('d.erase','HASH')

    def test_aria2_follows_magnet_to_real_job(self):
        client=self.client('aria2')
        meta=dict(status='complete',gid='a',followedBy=['b'])
        job=dict(status='complete',gid='b',totalLength='1024',completedLength='1024',
                 dir='/spool',bittorrent={'info':{'name':'Album'}})
        with patch.object(client,'call',side_effect=[meta,job]):
            self.assertEqual(client.status(['a'])['a']['path'],'/spool/Album')
        with patch.object(client,'call',side_effect=[meta,job,None,None]) as rpc:
            client.remove('a')
            self.assertEqual(rpc.call_args_list[-2].args,('removeDownloadResult','b'))
            self.assertEqual(rpc.call_args.args,('removeDownloadResult','a'))
