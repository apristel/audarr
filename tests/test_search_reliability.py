"""Regressions reproduced from actual rejected albums, with no live services."""
import json
import io
import unittest
import urllib.error
import urllib.parse
from unittest import mock
from xml.sax.saxutils import escape
from audarr import config, decision, indexers, library, search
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

if __name__=='__main__':unittest.main()
