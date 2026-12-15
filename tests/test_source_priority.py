import tempfile,unittest,os,time
from unittest.mock import patch
from audarr import api,config,db,search,soulseek,clients,indexers
from audarr.__main__ import seed

class SourcePriority(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();config.CONFIG_DIR=self.tmp.name;config.load();db.init(config.path('audarr.db'));seed()
  self.a=db.insert('artists',{'mbid':'artist','name':'Artist','path':self.tmp.name,'quality_profile_id':1,'metadata_profile_id':1})
  self.al=db.insert('albums',{'artist_id':self.a,'mbid':'album','title':'Album','album_type':'Album','track_count':1,'monitored':1})
  self.t=db.insert('tracks',{'album_id':self.al,'mbid':'song','number':1,'title':'Song','duration':180})
 def tearDown(self):db.conn().close();db._local.c=None;self.tmp.cleanup()
 def test_priority_requires_exactly_the_three_supported_sources(self):
  with self.assertRaises(ValueError):config.update('search',{'source_priority':['torrent','torrent','soulseek']})
  config.update('search',{'source_priority':['soulseek','torrent','usenet']})
  self.assertEqual(config.get('search')['source_priority'][0],'soulseek')
 def test_soulseek_first_stops_before_indexers_when_it_queues(self):
  config.update('search',{'source_priority':['soulseek','torrent','usenet'],'automatic_soulseek':True})
  with patch.object(soulseek,'settings',return_value={'enabled':True}),patch.object(soulseek,'auto_search_album',return_value={'grabbed':True}) as auto,patch.object(indexers,'enabled') as ix:
   self.assertTrue(search.search_album(self.al)['grabbed']);auto.assert_called_once_with(self.al);ix.assert_not_called()
 def test_soulseek_automatic_search_requires_opt_in(self):
  config.update('search',{'source_priority':['soulseek','torrent','usenet']})
  with patch.object(soulseek,'settings',return_value={'enabled':True}),patch.object(soulseek,'auto_search_album') as auto,patch.object(indexers,'enabled',return_value=[]):
   self.assertFalse(search.search_album(self.al)['grabbed']);auto.assert_not_called()
 def test_soulseek_queues_only_suggested_profile_quality(self):
  config.get('host')['library_only']=False
  with patch.object(soulseek,'settings',return_value={'enabled':True}),patch.object(soulseek,'find_sources',return_value={'candidates':[{'suggested':False,'quality_id':'flac','token':'bad'},{'suggested':True,'quality_id':'flac','token':'good'}]}),patch.object(soulseek,'queue_batch',return_value={'queued':[{'track_id':self.t}]}) as queue:
   result=soulseek.auto_search_album(self.al)
  self.assertTrue(result['grabbed']);self.assertEqual(queue.call_args.args[0][0]['token'],'good')
 def test_torrent_import_is_copied_before_the_completed_job_is_removed(self):
  cid=db.insert('download_clients',{'name':'qbit','kind':'qbittorrent','enabled':1,'settings':'{}'})
  d={'id':1,'client_id':cid,'album_id':self.al,'artist_id':self.a,'download_id':'abc','title':'Album','quality':'flac'}
  cli=unittest.mock.Mock()
  with patch.object(search.importer,'import_album',return_value={'imported':1}),patch.object(search.db,'update'),patch.object(search.notify,'send'):
   result=search._import(d,self.tmp.name,cli)
   self.assertTrue(result['ok']);self.assertEqual(search.importer.import_album.call_args.kwargs['mode'],'copy');cli.remove.assert_called_once_with('abc',delete_files=True)
 def test_clients_are_selected_by_protocol(self):
  db.insert('download_clients',{'name':'torrent','kind':'qbittorrent','enabled':1,'priority':1,'settings':'{}'})
  db.insert('download_clients',{'name':'usenet','kind':'nzbget','enabled':1,'priority':5,'settings':'{}'})
  self.assertEqual(clients.first_enabled('usenet')[0]['kind'],'nzbget');self.assertEqual(clients.first_enabled('torrent')[0]['kind'],'qbittorrent')
 def test_torrent_add_sets_stop_limits_and_accepts_current_api_response(self):
  q=clients.QBittorrent({'host':'localhost','port':8080})
  calls=[]
  def request(path,**kwargs):
   calls.append((path,kwargs));return '2.17.0' if path=='/app/webapiVersion' else {'added_torrent_ids':['abc'],'failure_count':0}
  with patch.object(q,'_request',side_effect=request):self.assertEqual(q.add('magnet:?xt=urn:btih:abc','album','music'),'abc')
  data=calls[1][1]['body'];self.assertIn(b'name="ratioLimit"\r\n\r\n0',data);self.assertIn(b'name="shareLimitAction"\r\n\r\nStop',data)
 def test_no_client_removal_when_import_is_blocked(self):
  cid=db.insert('download_clients',{'name':'qbit','kind':'qbittorrent','enabled':1,'settings':'{}'})
  d={'id':1,'client_id':cid,'album_id':self.al,'artist_id':self.a,'download_id':'abc','title':'Album','quality':'flac'}
  cli=unittest.mock.Mock()
  with patch.object(search.importer,'import_album',side_effect=search.importer.ImportBlocked('no match')),patch.object(search.db,'update'),patch.object(search.db,'insert'),patch.object(search.notify,'send'):
   self.assertFalse(search._import(d,self.tmp.name,cli)['ok']);cli.remove.assert_not_called()
 def test_soulseek_does_not_queue_a_downgrade(self):
  path=os.path.join(self.tmp.name,'existing.flac');open(path,'wb').close()
  fid=db.insert('track_files',{'album_id':self.al,'artist_id':self.a,'path':path,'quality':'flac'})
  db.update('tracks',self.t,{'track_file_id':fid})
  with patch.object(soulseek,'settings',return_value={'enabled':True}),patch.object(soulseek,'find_sources') as find,patch.object(soulseek,'queue_batch') as queue:
   self.assertFalse(soulseek.auto_search_album(self.al)['grabbed']);find.assert_not_called();queue.assert_not_called()
 def test_soulseek_only_does_not_warn_that_no_download_sources_exist(self):
  with patch.object(soulseek,'settings',return_value={'enabled':True}):
   warnings=api.health(None,{}, {})
  self.assertFalse(any(item['source'] in ('Indexers','Download clients') for item in warnings))
 def test_torrent_in_library_root_is_blocked_before_copy_or_cleanup(self):
  cid=db.insert('download_clients',{'name':'qbit','kind':'qbittorrent','enabled':1,'settings':'{}'})
  db.insert('root_folders',{'path':self.tmp.name})
  d={'id':1,'client_id':cid,'album_id':self.al,'artist_id':self.a,'download_id':'abc','title':'Album','quality':'flac'}
  cli=unittest.mock.Mock()
  with patch.object(search.importer,'import_album') as imp,patch.object(search.db,'update'),patch.object(search.db,'insert'),patch.object(search.notify,'send'):
   result=search._import(d,os.path.join(self.tmp.name,'album'),cli)
   self.assertFalse(result['ok']);self.assertIn('overlaps',result['reason']);imp.assert_not_called();cli.remove.assert_not_called()
 def test_old_qbittorrent_is_rejected_before_adding_a_torrent(self):
  q=clients.QBittorrent({'host':'localhost','port':8080})
  with patch.object(q,'_request',return_value='2.11.0') as request:
   with self.assertRaisesRegex(Exception,'Update qBittorrent'):q.add('magnet:?xt=urn:btih:abc','album','music')
   self.assertEqual(request.call_count,1)
 def test_partial_soulseek_batch_retries_remaining_tracks_after_import(self):
  import json
  guid=json.dumps({'automatic_batch':'batch'})
  db.insert('downloads',{'album_id':self.al,'artist_id':self.a,'download_id':'soulseek:one','status':'imported','guid':guid})
  second=db.insert('downloads',{'album_id':self.al,'artist_id':self.a,'download_id':'soulseek:two','status':'downloading','guid':guid})
  d={'album_id':self.al,'guid':guid}
  with patch.object(soulseek.jobs,'enqueue') as enqueue:
   soulseek.continue_automatic_batch(d);enqueue.assert_not_called()
   db.update('downloads',second,{'status':'blocked'});soulseek.continue_automatic_batch(d);enqueue.assert_not_called()
   db.update('downloads',second,{'status':'imported'});soulseek.continue_automatic_batch(d)
   enqueue.assert_called_once_with('AlbumSearch',{'album_id':self.al},trigger='source-fallback')
 def test_torznab_attributes_are_parsed(self):
  xml='<rss xmlns:torznab="http://torznab.com/schemas/2015/feed"><channel><item><title>Artist Album FLAC</title><link>magnet:?xt=urn:btih:abc</link><torznab:attr name="category" value="3000"/><torznab:attr name="size" value="123"/></item></channel></rss>'
  parsed=indexers._parse(xml,'Test');self.assertEqual(parsed[0]['size'],123);self.assertEqual(parsed[0]['categories'],['3000'])

if __name__=='__main__':unittest.main()
