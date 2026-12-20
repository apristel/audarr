import tempfile
import unittest
from pathlib import Path
from audarr import api, db


class HistorySort(unittest.TestCase):
    def test_sort_before_paging_with_filter(self):
        with tempfile.TemporaryDirectory() as tmp:
            db.init(str(Path(tmp) / 'audarr.db'))
            try:
                for i, (title, quality) in enumerate([('Beta','mp3-128'), ('alpha','mp3-320'), ('Z','aac')]):
                    db.insert('history', dict(event='imported' if i<2 else 'grabbed', date=i,
                                              source_title=title, quality=quality))
                def first(**q):
                    return api.history(None, dict(pageSize=1, **q), {})['records'][0]['source_title']
                self.assertEqual(first(), 'Z')
                self.assertEqual(first(sort='source',direction='asc'), 'alpha')
                self.assertEqual(first(sort='source',direction='asc',page=2), 'Beta')
                self.assertEqual(first(sort='quality',event='imported'), 'alpha')
                self.assertEqual(first(sort='quality',event='imported',direction='asc'), 'Beta')
                self.assertEqual(first(sort='invalid'), 'Z')
            finally:
                db.conn().close()
                db._local.c=None
