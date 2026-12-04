"""Regressions reproduced from actual rejected albums, with no live services."""
import json
import io
import tempfile
import unittest
import urllib.error
import urllib.parse
from unittest import mock
from xml.sax.saxutils import escape
from audarr import config, db, decision, indexers, library, search
from audarr.__main__ import seed
from audarr.util import HttpError, credit_names, http

PROFILE={'name':'Any','items':['mp3-vbr','mp3-320','flac','flac-24'],'cutoff':'flac'}
IX={'id':1,'name':'Test indexer','settings':{'url':'https://indexer.test','api_key':'never-store-this'}}

def feed(titles,total=None,offset=0):
    response='' if total is None else f'<newznab:response offset="{offset}" total="{total}"/>'
    items=''.join(f'<item><title>{escape(t)}</title><guid>{escape(t)}</guid><enclosure url="https://download.test/private" length="300000000"/></item>' for t in titles)
    return '<rss xmlns:newznab="http://www.newznab.com/DTD/2010/feeds/attributes/"><channel>'+response+items+'</channel></rss>'

class IndexerPaging(unittest.TestCase):
    def setUp(self):indexers._cooldowns.clear()
    def tearDown(self):indexers._cooldowns.clear()
    def query(self,url,**kwargs):return urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)

    def test_correct_album_on_second_page_is_found_and_stops_without_scanning_every_page(self):
        calls=[];attempts=[]
        def fetch(url,**kwargs):
            q=self.query(url);calls.append(q);offset=int(q['offset'][0])
            return feed(['Aerosmith-Another Album %d-FLAC'%i for i in range(100)],300,0) if not offset else feed(['Aerosmith-Aerosmith-1973-CD-FLAC'],300,offset)
        with mock.patch.object(indexers,'http',side_effect=fetch):
            rows=indexers.search(IX,'Aerosmith','Aerosmith',accept=lambda rows:any(r['title']=='Aerosmith-Aerosmith-1973-CD-FLAC' for r in rows),diagnostics=attempts)
        self.assertEqual(len(rows),101);self.assertEqual([q['offset'][0] for q in calls],['0','0','100'])
        self.assertNotIn('never-store-this',json.dumps(attempts));self.assertNotIn('https://',json.dumps(attempts))

    def test_five_wrong_music_results_do_not_suppress_plain_text_fallback(self):
        def fetch(url,**kwargs):
            q=self.query(url)
            return feed(['Wrong artist %d-FLAC'%i for i in range(5)]) if q['t']==['music'] else feed(['Artist-Correct Album-FLAC'])
        with mock.patch.object(indexers,'http',side_effect=fetch) as http:
            rows=indexers.search(IX,'Artist','Correct Album',accept=lambda rows:any('Correct Album' in r['title'] for r in rows))
        self.assertEqual(http.call_count,2);self.assertTrue(any('Correct Album' in r['title'] for r in rows))

    def test_short_server_pages_use_reported_total_and_keep_query_paging_independent(self):
        def fetch(url,**kwargs):
            q=self.query(url);offset=int(q['offset'][0]);return feed(['Post %d'%offset],3,offset)
        with mock.patch.object(indexers,'http',side_effect=fetch) as http:
            rows=indexers.search(IX,'Artist','Album')
        self.assertEqual(len(rows),3);self.assertEqual(http.call_count,6)

    def test_repeated_pages_and_unknown_totals_are_bounded(self):
        same=feed(['Post %d'%i for i in range(100)])
        with mock.patch.object(indexers,'http',return_value=same) as http:
            rows=indexers.search(IX,'Artist','Album')
        self.assertEqual(len(rows),100);self.assertEqual(http.call_count,4)
        attempts=[]
        def fetch(url,**kwargs):
            q=self.query(url);offset=int(q['offset'][0]);return feed(['%s Post %d'%(q['t'][0],offset+i) for i in range(100)])
        with mock.patch.object(indexers,'http',side_effect=fetch) as http:indexers.search(IX,'Artist','Album',diagnostics=attempts)
        self.assertEqual(http.call_count,indexers.MAX_SEARCH_PAGES*2);self.assertTrue(attempts[-1]['limited'])

    def test_unsupported_music_falls_back_and_later_errors_preserve_candidates(self):
        def fetch(url,**kwargs):
            q=self.query(url)
            if q['t']==['music']:raise HttpError('Unsupported music search',400)
            return feed(['Artist-Album-FLAC'])
        with mock.patch.object(indexers,'http',side_effect=fetch):self.assertEqual(len(indexers.search(IX,'Artist','Album')),1)
        def partial(url,**kwargs):
            if self.query(url)['t']==['search']:raise HttpError('Unavailable',502)
            return feed(['Artist-Other-FLAC'])
        attempts=[]
        with mock.patch.object(indexers,'http',side_effect=partial):self.assertEqual(len(indexers.search(IX,'Artist','Album',diagnostics=attempts)),1)
        self.assertIn('502',attempts[-1]['error'])

    def test_search_time_budget_preserves_candidates_and_reports_incomplete_work(self):
        attempts=[]
        with mock.patch.object(indexers.time,'monotonic',side_effect=[0,0,10]),mock.patch.object(indexers,'http',return_value=feed(['Wrong Album'])) as http:
            rows=indexers.search(IX,'Artist','Album',deadline=5,diagnostics=attempts)
        self.assertEqual(len(rows),1);self.assertEqual(http.call_count,1)
        self.assertEqual(http.call_args.kwargs['timeout'],5)
        self.assertTrue(attempts[-1]['limited']);self.assertIn('time budget',attempts[-1]['error'])

    def test_rate_limit_stops_fallback_and_holds_search_and_rss_without_more_requests(self):
        attempts=[]
        with mock.patch.object(indexers,'http',side_effect=HttpError('Request limit reached',429,'120')) as http:
            with self.assertRaises(HttpError):indexers.search(IX,'Artist','Album',diagnostics=attempts)
            with self.assertRaises(HttpError):indexers.search(IX,'Artist','Other Album')
            with self.assertRaises(HttpError):indexers.rss(IX)
        self.assertEqual(http.call_count,1);self.assertTrue(attempts[-1]['rate_limited'])
        self.assertTrue(attempts[-1]['limited'])
        with mock.patch.object(indexers.time,'monotonic',return_value=10**15),mock.patch.object(indexers,'http',return_value=feed([])) as http:
            indexers.search(IX,'Artist','Album')
        self.assertEqual(http.call_count,2)

    def test_newznab_request_limit_and_partial_rate_limited_results_are_reported(self):
        with mock.patch.object(indexers,'http',return_value='<error code="500" description="Request limit reached"/>') as http:
            with self.assertRaises(HttpError) as caught:indexers.search(IX,'Artist','Album')
        self.assertEqual(caught.exception.status,429);self.assertEqual(http.call_count,1)
        indexers._cooldowns.clear();attempts=[]
        def fetch(url,**kwargs):
            if self.query(url)['t']==['music']:return feed(['Wrong Album'])
            raise HttpError('Too many requests',429)
        with mock.patch.object(indexers,'http',side_effect=fetch):rows=indexers.search(IX,'Artist','Album',diagnostics=attempts)
        self.assertEqual(len(rows),1);self.assertTrue(attempts[-1]['rate_limited'])

    def test_http_rate_limit_preserves_retry_after_without_exposing_the_request_key(self):
        url='https://indexer.test/api?apikey=private-key'
        failure=urllib.error.HTTPError(url,429,'Too many requests',{'Retry-After':'120'},io.BytesIO(b'limit reached'))
        with mock.patch('audarr.util.urllib.request.urlopen',side_effect=failure):
            with self.assertRaises(HttpError) as caught:http(url)
        self.assertEqual(caught.exception.retry_after,'120')
        self.assertNotIn('private-key',str(caught.exception));self.assertEqual(caught.exception.status,429)

class AlbumCredits(unittest.TestCase):
    def check(self,title,artist,album,credit):
        return decision.evaluate({'title':title,'size':300000000}, {'name':artist},
            {'title':album,'artist_credit':credit,'album_type':'Album'},PROFILE,settings=config.DEFAULTS['search'],expected_tracks=6)

    def test_soul_junction_accepts_the_albums_actual_featured_lineup(self):
        credit='The Red Garland Quintet featuring John Coltrane and Donald Byrd'
        result=self.check('The Red Garland Quintet Featuring John Coltrane and Donald Byrd-Soul Junction-Remastered-WEB-2026-UVU','John Coltrane','Soul Junction',credit)
        self.assertTrue(result.approved,result.rejections)
        unrelated=self.check('Unknown Artist featuring John Coltrane-Soul Junction-WEB-FLAC','John Coltrane','Soul Junction',credit)
        self.assertFalse(unrelated.approved)

    def test_lead_credit_is_album_specific_and_used_before_long_collaborator_lists(self):
        credit='Mal Waldron with Jackie McLean, John Coltrane, Idrees Sulieman, Sahib Shihab, and Bill Hardman'
        ar={'name':'John Coltrane','names':library.artist_names({'name':'John Coltrane'},credit)}
        self.assertEqual(search.search_names(ar,{'artist_credit':credit})[0],'Mal Waldron')
        result=self.check('Mal Waldron-Mal 2-1957-FLAC','John Coltrane','Mal/2',credit)
        self.assertTrue(result.approved,result.rejections)
        self.assertFalse(self.check('Mal Waldron-Mal 2-FLAC','John Coltrane','Mal/2','John Coltrane').approved)
        self.assertEqual(credit_names('Earth, Wind & Fire'),['Earth, Wind & Fire'])
        self.assertEqual(credit_names('Various Artists'),[])
        self.assertEqual(credit_names('Hank Williams, Jr. & Lois Johnson'),['Hank Williams, Jr. & Lois Johnson'])
        self.assertFalse(self.check('Hank Williams-Same Album-FLAC','Hank Williams, Jr.','Same Album','Hank Williams, Jr. & Lois Johnson').approved)

    def test_album_words_in_a_collaborators_name_do_not_hide_a_repeated_album_title(self):
        result=self.check('Waylon Jennings And Willie Nelson-Waylon And Willie-1978-FLAC','Willie Nelson','Waylon & Willie','Waylon Jennings & Willie Nelson')
        self.assertTrue(result.approved,result.rejections)
        self.assertFalse(self.check('Waylon And Willie-Somebody Else-Willie Nelson-FLAC','Willie Nelson','Waylon & Willie','Willie Nelson').approved)

    def test_failure_evidence_keeps_releases_and_all_reasons_without_private_urls(self):
        d=self.check('Other Artist-Wrong Album-FLAC','John Coltrane','Mal/2','John Coltrane')
        d.release.update(download_url='private-api-key',guid='secret-guid')
        details=search.failed_search_details([d],[],[{'indexer':'Test','limited':True}])
        self.assertEqual(details['results'],1);self.assertTrue(details['limited'])
        self.assertGreaterEqual(len(details['rejection_counts']),2)
        self.assertEqual(details['rejected_releases'][0]['title'],d.release['title'])
        self.assertNotIn('private-api-key',json.dumps(details));self.assertNotIn('secret-guid',json.dumps(details))

    def test_numeric_album_title_cannot_be_taken_from_a_different_artists_name(self):
        for title in ('Alabama 3 - Blues (2016) FLAC','Alabama 3 - Step 13 (Deluxe) (2021) FLAC','Alabama 3 - The 12 Step Plan (2009) FLAC'):
            self.assertFalse(self.check(title,'Alabama','#3','Alabama').approved,title)
        self.assertTrue(self.check('Alabama - #3 - 1979 - FLAC','Alabama','#3','Alabama').approved)

    def test_a_contained_title_is_not_the_christmas_album_with_a_longer_title(self):
        wrong=self.check('Frank Sinatra-Christmas Songs By Sinatra-24BIT-192KHZ-WEB-FLAC-1994-OBZEN','Frank Sinatra','Songs by Sinatra','Frank Sinatra')
        self.assertFalse(wrong.approved)
        for title in ('Frank Sinatra-Songs By Sinatra-FLAC','Frank Sinatra-1947-Remastered-Songs By Sinatra-FLAC','Frank Sinatra-20th Anniversary Edition-Songs By Sinatra-FLAC'):
            result=self.check(title,'Frank Sinatra','Songs by Sinatra','Frank Sinatra')
            self.assertTrue(result.approved,(title,result.rejections))

    def test_artist_hyphens_and_collaborators_remain_valid_at_the_separator(self):
        for title,artist,album in [('Run-DMC-Raising Hell-1986-FLAC','Run-DMC','Raising Hell'),('Ryan Bingham And The Dead Horses-Junky Star-2010-FLAC','Ryan Bingham','Junky Star')]:
            result=self.check(title,artist,album,artist)
            self.assertTrue(result.approved,(title,result.rejections))


class AlbumSearchFlow(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='audarr-search-regression-')
        config.CONFIG_DIR=self.temp.name;config.load();db.init(config.path('audarr.db'));seed()
        indexers._cooldowns.clear()
        self.artist=db.insert('artists',{'mbid':'search-artist','name':'Aerosmith','path':self.temp.name,
            'quality_profile_id':1,'metadata_profile_id':1,'aliases':'["Old Aerosmith", "Another Aerosmith"]'})
        self.album=db.insert('albums',{'artist_id':self.artist,'mbid':'search-album','title':'Aerosmith','album_type':'Album','track_count':10,'monitored':1})
        self.ix=db.insert('indexers',{'name':IX['name'],'kind':'newznab','enabled':1,'search':1,'rss':1,'settings':json.dumps(IX['settings'])})

    def tearDown(self):
        db.conn().close();db._local.c=None;self.temp.cleanup();indexers._cooldowns.clear()

    def test_automatic_search_uses_album_decisions_then_grabs_the_later_page_match(self):
        def fetch(url,**kwargs):
            q=urllib.parse.parse_qs(urllib.parse.urlsplit(url).query);offset=int(q['offset'][0])
            return feed(['Aerosmith-Wrong Album %d-FLAC'%i for i in range(100)],101,0) if not offset else feed(['Aerosmith-Aerosmith-1973-FLAC'],101,100)
        with mock.patch.object(indexers,'http',side_effect=fetch),mock.patch.object(search,'grab') as grab:
            result=search.search_album(self.album)
        self.assertTrue(result['grabbed']);grab.assert_called_once()
        self.assertEqual(grab.call_args.args[1]['title'],'Aerosmith-Aerosmith-1973-FLAC')
        self.assertFalse(db.q('SELECT * FROM history'))

    def test_unsuccessful_search_saves_real_rejection_evidence(self):
        with mock.patch.object(indexers,'http',return_value=feed(['Other Artist-Another Album-FLAC'])),mock.patch.object(search,'grab') as grab:
            result=search.search_album(self.album)
        self.assertFalse(result['grabbed']);grab.assert_not_called()
        history=db.jload(db.q1("SELECT data FROM history WHERE event='searchFailed'")['data'])
        self.assertEqual(history['results'],1)
        self.assertEqual(history['rejected_releases'][0]['title'],'Other Artist-Another Album-FLAC')
        self.assertIn('Artist name not found (or only as "feat.")',history['rejected_releases'][0]['rejections'])
        self.assertNotIn('never-store-this',json.dumps(history));self.assertNotIn('download.test',json.dumps(history))

    def test_rate_limited_indexer_is_not_retried_under_every_artist_alias(self):
        with mock.patch.object(indexers,'http',side_effect=HttpError('Request limit reached',429)) as http,mock.patch.object(search,'grab') as grab:
            result=search.search_album(self.album,interactive=True)
        self.assertEqual(http.call_count,1);grab.assert_not_called()
        self.assertTrue(result['limited']);self.assertTrue(result['errors'])
        self.assertEqual(result['releases'],[])
        self.assertIsNone(db.q1('SELECT last_search FROM albums WHERE id=?',(self.album,))['last_search'])

    def test_all_indexers_limited_pauses_bulk_search_without_marking_other_albums_searched(self):
        with mock.patch.object(library,'wanted_missing',return_value=([{'id':self.album,'last_search':0},{'id':999,'last_search':0}],2)),mock.patch.object(library,'wanted_cutoff',return_value=([],0)),mock.patch.object(search,'search_album',return_value={'grabbed':False,'rate_limited':True}) as find:
            result=search.search_missing()
        self.assertTrue(result['rate_limited']);self.assertEqual(result['searched'],1);find.assert_called_once_with(self.album)

    def test_unavailable_indexer_does_not_postpone_the_next_automatic_search_for_twelve_hours(self):
        with mock.patch.object(indexers,'http',side_effect=HttpError('cannot reach indexer')):
            result=search.search_album(self.album)
        self.assertTrue(result['incomplete']);self.assertFalse(result['rate_limited'])
        self.assertIsNone(db.q1('SELECT last_search FROM albums WHERE id=?',(self.album,))['last_search'])

    def test_one_rate_limited_indexer_does_not_hide_a_match_from_another(self):
        db.insert('indexers',{'name':'Other indexer','kind':'newznab','enabled':1,'search':1,'settings':json.dumps({'url':'https://other.test'})})
        def fetch(url,**kwargs):
            if urllib.parse.urlsplit(url).hostname=='indexer.test':raise HttpError('Request limit reached',429)
            return feed(['Aerosmith-Aerosmith-1973-FLAC'])
        with mock.patch.object(indexers,'http',side_effect=fetch),mock.patch.object(search,'grab') as grab:
            result=search.search_album(self.album,interactive=True)
        self.assertTrue(any(r['approved'] for r in result['releases']));self.assertTrue(result['errors']);grab.assert_not_called()

if __name__=='__main__':unittest.main()
