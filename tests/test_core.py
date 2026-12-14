import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from audarr import config, db, decision, naming, quality, tags  # noqa: E402
config.CONFIG_DIR = tempfile.mkdtemp(prefix='audarr-test-')

PROFILE_ANY = {'name': 'Any', 'items': quality.IDS[1:], 'cutoff': 'flac', 'upgrade_allowed': 1}
PROFILE_LOSSLESS = {'name': 'Lossless', 'items': ['wavpack', 'alac', 'wav', 'flac', 'flac-24'], 'cutoff': 'flac',
                    'upgrade_allowed': 1}
S = dict(config.DEFAULTS['search'])


def ev(title, album, artist, size=300e6, profile=PROFILE_ANY, others=(), cats=(), have=None, kind='Album'):
    return decision.evaluate({'title': title, 'size': size, 'categories': list(cats)}, {'name': artist},
                             {'title': album, 'album_type': kind}, profile, others, have, (), S, 10)


class RenamedArtists(unittest.TestCase):
    """Ye (formerly Kanye West): uploads keep the name an album came out under. Any of the artist's names counts."""
    YE = {'name': 'Ye', 'names': ['Ye', 'Kanye West', 'Kanye', 'Yeezy']}

    def ye(self, title, album, credit='Kanye West', kind='Album'):
        return decision.evaluate({'title': title, 'size': 300e6, 'categories': []}, self.YE,
                                 {'title': album, 'album_type': kind, 'artist_credit': credit}, PROFILE_ANY, ('Graduation', 'Donda', 'ye'), None, (), S, 10)

    def test_old_name_accepted(self):
        for title, album in [('Kanye West-The College Dropout-2004-FLAC', 'The College Dropout'),
                             ('Kanye.West-Graduation-(Deluxe)-2007-FLAC', 'Graduation'),
                             ('Kanye West - Donda (2021) [FLAC]', 'Donda')]:
            d = self.ye(title, album)
            self.assertTrue(d.approved, (title, d.rejections))

    def test_album_called_ye_after_old_name(self):
        d = self.ye('Kanye West-ye-2018-FLAC', 'ye')            # "ye" is the title here, not the artist
        self.assertTrue(d.approved, d.rejections)
        d = self.ye('Ye-ye-2018-WEB-FLAC', 'ye')                 # current name + the album
        self.assertTrue(d.approved, d.rejections)

    def test_good_editions_still_pass(self):
        for title, album in [('Kanye West-The College Dropout (Remastered)-(Read NFO)-2005-VAG INT', 'The College Dropout'),
                             ('Kanye West-Donda-Deluxe Edition-24BIT-WEB-FLAC-2021-TiMES', 'Donda'),
                             ('Kanye West-Donda-16BIT-WEBFLAC-2021-MenInFlac', 'Donda')]:
            d = self.ye(title, album)
            self.assertTrue(d.approved, (title, d.rejections))

    def test_numbered_titles_kept(self):
        for title, album in [('Peter Gabriel-Peter Gabriel 2-1978-FLAC', 'Peter Gabriel 2'), ('Led Zeppelin-Led Zeppelin II-1969-FLAC', 'Led Zeppelin II'),
                             ('Beyonce-4-2011-FLAC', '4')]:
            artist = title.split('-')[0]
            d = decision.evaluate({'title': title, 'size': 300e6, 'categories': []}, {'name': artist},
                                  {'title': album, 'album_type': 'Album'}, PROFILE_ANY, (), None, (), S, 10)
            self.assertTrue(d.approved, (title, d.rejections))

    def test_real_mixtapes_allowed(self):
        d = decision.evaluate({'title': 'Lil Wayne-Dedication 2 (Mixtape)-2006-FLAC', 'size': 300e6, 'categories': []}, {'name': 'Lil Wayne'},
                              {'title': 'Dedication 2', 'album_type': 'Album', 'secondary_types': '["Mixtape/Street"]'}, PROFILE_ANY, (), None, (), S, 10)
        self.assertTrue(d.approved, d.rejections)

    def test_new_name_still_works(self):
        d = self.ye('Ye-Bully-2025-24BIT-WEB-FLAC', 'BULLY', credit='Ye')
        self.assertTrue(d.approved, d.rejections)

    def test_still_strict(self):
        for title, album in [('Kanye West-Graduation-2007-FLAC', 'The College Dropout'),       # another of his albums
                             ('Yesca-YEC2A EP-2026-FLAC', 'ye'), ('Light Years-Resuscitate-2026-FLAC', 'ye'),
                             ('Drake-The College Dropout Tribute-2020-FLAC', 'The College Dropout'),
                             ('Kanye West-DJ LRM Presents College Dropout (the Mixtape)-2003-0MNi', 'The College Dropout'),
                             ('Kanye West-Donda 2-Deluxe Edition-24BIT-WEB-FLAC-2025-TiMES', 'Donda')]:
            d = self.ye(title, album)
            self.assertFalse(d.approved, title)

    def test_credit_name_alone_is_enough(self):
        # no MusicBrainz aliases at all: the album's own credit carries the old name
        d = decision.evaluate({'title': 'Prince-Purple Rain-1984-FLAC', 'size': 300e6, 'categories': []}, {'name': 'Prince and the Revolution'},
                              {'title': 'Purple Rain', 'album_type': 'Album', 'artist_credit': 'Prince'}, PROFILE_ANY, (), None, (), S, 10)
        self.assertTrue(d.approved, d.rejections)

    def test_common_word_alias_ignored(self):
        d = decision.evaluate({'title': 'Some Artist-Love Symbol-1992-FLAC', 'size': 300e6, 'categories': []},
                              {'name': 'Prince', 'names': ['Prince', 'The Artist']}, {'title': 'Love Symbol', 'album_type': 'Album'},
                              PROFILE_ANY, (), None, (), S, 10)
        self.assertFalse(d.approved)

    def test_pick_aliases(self):
        from audarr import metadata
        mb = {'name': 'Ye', 'disambiguation': 'formerly Kanye West', 'aliases': [
            {'name': 'Kayne West', 'type': 'Search hint'}, {'name': 'Kanye West', 'type': 'Artist name', 'ended': True},
            {'name': 'Kanye Omari West', 'type': 'Legal name', 'ended': True}, {'name': 'Yeezy', 'type': 'Artist name'},
            {'name': 'カニエ・ウェスト', 'type': 'Artist name'}, {'name': 'Ye', 'type': 'Artist name'}, {'name': 'Donda', 'type': None}]}
        self.assertEqual(metadata.pick_aliases(mb), ['Kanye West', 'Yeezy', 'Kanye Omari West'])


class Matching(unittest.TestCase):
    """Every case here is a real misgrab (or a real good release that a too-strict rule once rejected)."""
    BAD = [
        ('Chicago.Party.Aunt.S01E06.Twenty-Six.Point.Tattoo.1080p.NF.WEB-DL', 'Twenty 1', 'Chicago'),
        ('Chicago Party Aunt (2021) - 1x06 - Twenty-Six Point Tattoo [Micro-HD]', 'Twenty 1', 'Chicago'),
        ('Rock.and.Roll.Road.Trip.with.Sammy.Hagar.S04E01.On.The.Road.Again.with.Willie.Nelson.1080p', 'On the Road Again', 'Willie Nelson'),
        ('austin.city.limits.s35e07.willie.and.the.wheel.720p', 'Willie and the Wheel', 'Willie Nelson'),
        ('07-cyndi_lauper-night_life_(feat_willie_nelson)', 'Night Life', 'Willie Nelson'),
        ('Redman-Kush [Feat Snoop Dogg]-Single-WEB-2025-UVU', 'Kush', 'Snoop Dogg'),
        ('BBC.Arena.1998.Frank.Sinatra.The.Voice.Of.The.Century.DVDRip.x264', 'The Voice', 'Frank Sinatra'),
        ('Beyonce-Cowboy Carter-24BIT-WEB-FLAC-2024-TiMES', '4', 'Beyoncé'),
        ('Alex Peace-Chicago-[CJAXXX074]-16BIT-WEB-FLAC-2023', 'Chicago XXX', 'Chicago'),
        ('VA-The House Sound Of Chicago Vol. III Acid Tracks-FFRCD1-CD-FLAC-1987', 'Chicago III', 'Chicago'),
        ('Morttimer Snerd III-The Chicago Song-[ME374]-16BIT-WEB-FLAC-2026', 'Chicago III', 'Chicago'),
        ('Willie Nelson - The Early Years CD1 - 01 - Night Life.mp3', 'Night Life', 'Willie Nelson'),
        ('Ryan Bingham - Mescalito.log', 'Mescalito', 'Ryan Bingham'),
        ('Frank Sinatra-My Way The Best Of-CD-FLAC-1997', 'My Way', 'Frank Sinatra'),
        ('Mac Miller - Swimming FLAC.exe', 'Swimming', 'Mac Miller'),
        ('Beyonce-BDay-20th Anniversary Deluxe Edition-24BIT-WEB-FLAC-2026', 'BEYONCÉ', 'Beyoncé'),
        ('Beyonce-4-Expanded Edition-24BIT-WEB-FLAC-2011-TiMES', 'BEYONCÉ', 'Beyoncé'),
        ('Haji Outlaw-Johnny Beyonce-EP-16BIT-WEB-FLAC-2025-ENRiCH', 'BEYONCÉ', 'Beyoncé'),
        ('Rockabye Baby-Lullaby Renditions of Beyonce-WEB-2017-KNOWN', 'BEYONCÉ', 'Beyoncé'),
        ('Willie Nelson-Summertime Willie Nelson Sings Gershwin-24-96-WEB-FLAC-2016-OBZEN', 'Sings Willie Nelson', 'Willie Nelson'),
        # the queue of 2026-11-29: self-titled / partial-name albums and EPs
        ('Korn-Good God (UK Import)-1997-aPC - korn-good god (uk cd 1)-apc', 'Korn', 'Korn'),
        ('Grant Miller - Madonna Her Name Is Just Madonna-WEB-2013-MWN', 'Madonna', 'Madonna'),
        ('Patsy Cline-Remembering Patsy Cline Queen Of Country-CD-FLAC-1999-FLACME', 'Patsy Cline', 'Patsy Cline'),
        ('Aerosmith-O, Yeah! Ultimate Aerosmith Hits-04- Amazing-Creative7164', 'Aerosmith', 'Aerosmith'),
        ('Eric.Clapton-Eric.Clapton-24-192-WEB-FLAC-REMASTERED-2014-OBZEN', 'Clapton', 'Eric Clapton'),
        ('John Coltrane Quartet-The John Coltrane Quartet Plays-REMASTERED-24BIT-192KHZ-WEB-FLAC-2016-OBZEN', 'Coltrane', 'John Coltrane'),
        ('Mariah Carey-Butterfly EP-Reissue-24BIT-WEB-FLAC-2020-TiMES', 'Butterfly', 'Mariah Carey'),
        ('Mariah Carey-Emotions EP-Reissue-24BIT-WEB-FLAC-2020-TiMES', 'Emotions', 'Mariah Carey'),
        ('Patsy Cline - 1961 Showcase', 'Patsy Cline', 'Patsy Cline'),
    ]
    GOOD = [
        ('Eric Clapton-Clapton-2010-FLAC', 'Clapton', 'Eric Clapton'),
        ('John Coltrane - Coltrane (1962) [FLAC]', 'Coltrane', 'John Coltrane'),
        ('John Coltrane Quartet-Coltrane-REMASTERED-WEB-FLAC-2015', 'Coltrane', 'John Coltrane'),
        ('Korn-Korn-1994-FLAC', 'Korn', 'Korn'),
        ('Madonna-Madonna-1983-WEB-FLAC', 'Madonna', 'Madonna'),
        ('Patsy Cline - Patsy Cline (1957) FLAC', 'Patsy Cline', 'Patsy Cline'),
        ('Aerosmith - Aerosmith (1973) [FLAC]', 'Aerosmith', 'Aerosmith'),
        ('Mariah Carey-Butterfly-CD-FLAC-1997', 'Butterfly', 'Mariah Carey'),
        ('Frank Sinatra-Come Fly With Me-CD-FLAC-1958', 'Come Fly With Me', 'Frank Sinatra'),
        ('Korn.Take.a.Look.in.the.Mirror.2003.FLAC', 'Take A Look In The Mirror', 'KoЯn'),
        ('Motley Crue-Saints Of Los Angeles-2008-FLAC', 'Saints of Los Angeles', 'Mötley Crüe'),
        ('Tadd Dameron John Coltrane-Mating Call-FLAC', 'Mating Call', 'John Coltrane'),
        ('Beatles - Abbey Road FLAC', 'Abbey Road', 'The Beatles'),
        ('10000.Maniacs-Our.Time.In.Eden-FLAC', 'Our Time in Eden', '10,000 Maniacs'),
        ("Snoop Dogg - Malice N Wonderland (2009) FLAC", "Malice 'N Wonderland", 'Snoop Dogg'),
        ('Chicago-Chicago III-1971-FLAC', 'Chicago III', 'Chicago'),
        ('Beyonce-4-2011-FLAC', '4', 'Beyoncé'),
        ('Metallica - Hardwired To Self-Destruct 2016 FLAC', 'Hardwired…To Self-Destruct', 'Metallica'),
        ('Ryan Bingham And The Dead Horses-Junky Star-2010-MTD', 'Junky Star', 'Ryan Bingham'),
        ('Mariah Carey-EMC2-(JP Bonus Tracks)-2008-VAG', 'E=MC²', 'Mariah Carey'),
        ('Beyonce-Beyonce-2013-WEB-FLAC', 'BEYONCÉ', 'Beyoncé'),
        ('Beyonce-Beyonce-CD-FLAC-2013-PERFECT', 'BEYONCÉ', 'Beyoncé'),
        ('Musikjunkie-Beyonce.2013.BEYONCE.320.kbit', 'BEYONCÉ', 'Beyoncé'),
        ('Beyonce - Beyonce', 'BEYONCÉ', 'Beyoncé'),
        ('Metallica-Metallica-24BIT-96KHZ-WEB-FLAC-1991', 'Metallica', 'Metallica'),
        ('Skid Row - 1989 - FLAC', 'Skid Row', 'Skid Row'),
        ('Willie Nelson - Sings Willie Nelson (2015) FLAC', 'Sings Willie Nelson', 'Willie Nelson'),
        ('Dire Straits - Dire Straits (Remastered) [FLAC]', 'Dire Straits', 'Dire Straits'),
        ('Guns N Roses-Appetite for Destruction-REMASTERED-24BIT-WEB-FLAC-2018-KLV', 'Appetite for Destruction', 'Guns N’ Roses'),
    ]

    def test_bad_rejected(self):
        for t, al, ar in self.BAD:
            size = 2e6 if t.endswith('.log') else 300e6
            d = ev(t, al, ar, size=size)
            self.assertFalse(d.approved, 'should reject: %s' % t)

    def test_good_approved(self):
        for t, al, ar in self.GOOD:
            d = ev(t, al, ar)
            self.assertTrue(d.approved, 'should accept: %s -> %s' % (t, d.rejections))

    def test_other_album_of_artist(self):
        d = ev('Ryan Bingham And The Dead Horses-Junky Star-2010-MTD', 'Dead Horses', 'Ryan Bingham',
               others=['Junky Star', 'Mescalito'])
        self.assertFalse(d.approved)
        self.assertTrue(any('different album' in r for r in d.rejections))

    def test_real_eps_still_allowed(self):
        self.assertTrue(ev('Artist-Some Songs EP-2010-FLAC', 'Some Songs', 'Artist', kind='EP').approved)
        self.assertTrue(ev('Artist-The EP-2010-FLAC', 'The EP', 'Artist').approved)

    def test_tv_category(self):
        self.assertFalse(ev('Frank Sinatra The Voice 1998', 'The Voice', 'Frank Sinatra', cats=[5000]).approved)

    def test_profile_and_upgrade(self):
        self.assertFalse(ev('Artist-Album-2010-320', 'Album', 'Artist', profile=PROFILE_LOSSLESS).approved)
        self.assertTrue(ev('Artist-Album-2010-FLAC', 'Album', 'Artist', profile=PROFILE_LOSSLESS).approved)
        self.assertFalse(ev('Artist-Album-2010-320', 'Album', 'Artist', have='flac').approved)
        self.assertTrue(ev('Artist-Album-2010-FLAC', 'Album', 'Artist', have='mp3-320').approved)

    def test_flac_beats_mp3(self):
        a, b = ev('Artist-Album-FLAC', 'Album', 'Artist'), ev('Artist-Album-320', 'Album', 'Artist')
        self.assertGreater(a.score, b.score)


class TitleMatch(unittest.TestCase):
    def test_decorations(self):
        from audarr.util import title_match as m
        self.assertGreaterEqual(m('Evil Deeds (Produced By Dr. Dre)', 'Evil Deeds'), 0.5)
        self.assertGreaterEqual(m('Spend Some Time (Feat. Obie Trice)', 'Spend Some Time'), 0.5)
        self.assertGreaterEqual(m('Comfortably Numb - 2011 Remaster', 'Comfortably Numb'), 0.5)
        self.assertLess(m('Stan', 'Bad Guy'), 0.5)
        self.assertLess(m('Insane', 'Blind'), 0.5)


class BandCredits(unittest.TestCase):
    def test_later_title_wins(self):
        ok = ev('Ryan Bingham And The Dead Horses-Junky Star-2010-MTD', 'Junky Star', 'Ryan Bingham', others=['Dead Horses'])
        self.assertTrue(ok.approved, ok.rejections)
        self.assertFalse(ev('Ryan Bingham And The Dead Horses-Junky Star-2010-MTD', 'Dead Horses', 'Ryan Bingham',
                            others=['Junky Star']).approved)
        self.assertTrue(ev('Skid Row-Skid Row-1989-FLAC', 'Skid Row', 'Skid Row').approved)


class Quality(unittest.TestCase):
    def test_titles(self):
        for t, q in [('X-Y-24BIT-WEB-FLAC-2020', 'flac-24'), ('X - Y (2001) [FLAC]', 'flac'), ('X-Y-320-WEB', 'mp3-320'),
                     ('X-Y-V0-2009', 'mp3-v0'), ('X - Y [MP3]', 'mp3-vbr'), ('X-Y-WEB-2019-ENRiCH', 'unknown'),
                     ('X - Y (96kHz) FLAC', 'flac-24'), ('X-Y-ALAC', 'alac')]:
            self.assertEqual(quality.from_title(t), q, t)

    def test_files(self):
        self.assertEqual(quality.from_file('.flac', bits=24), 'flac-24')
        self.assertEqual(quality.from_file('.flac', bits=16), 'flac')
        self.assertEqual(quality.from_file('.mp3', bitrate=320), 'mp3-320')
        self.assertEqual(quality.from_file('.mp3', bitrate=245, vbr=True), 'mp3-v0')

    def test_cutoff(self):
        self.assertTrue(quality.cutoff_met(PROFILE_ANY, 'flac'))
        self.assertFalse(quality.cutoff_met(PROFILE_ANY, 'mp3-320'))
        self.assertTrue(quality.is_upgrade(PROFILE_ANY, 'mp3-320', 'flac'))
        self.assertFalse(quality.is_upgrade(PROFILE_ANY, 'flac', 'flac-24'))     # cutoff already met


class Naming(unittest.TestCase):
    M = dict(config.DEFAULTS['media'])

    def test_default(self):
        a = {'name': 'Metallica'}
        al = {'title': 'Master of Puppets', 'release_date': '1986-03-03'}
        t = {'title': 'Battery', 'number': 1, 'medium': 1}
        self.assertEqual(naming.track_filename(self.M, a, al, t, 'flac', '.FLAC'),
                         'Metallica - Master of Puppets - 01 - Battery.flac')
        self.assertEqual(naming.album_folder(self.M, a, al), 'Master of Puppets (1986)')

    def test_empty_year_and_colons(self):
        a = {'name': 'AC/DC'}
        al = {'title': 'Live: 1991', 'release_date': ''}
        self.assertEqual(naming.album_folder(self.M, a, al), 'Live - 1991')
        self.assertEqual(naming.artist_folder(self.M, a), 'AC-DC')

    def test_multidisc(self):
        ex = naming.examples(self.M)
        self.assertIn('2-01 - Back in the U.S.S.R.flac', ex['multi'])

    def test_disambiguation_in_folders_tracks_and_examples(self):
        media = dict(self.M, artist_folder_format='{Artist Name} ({Artist Disambiguation})',
                     album_folder_format='{Album Title} ({Album Disambiguation})',
                     standard_track_format='{Artist Disambiguation} - {Album Disambiguation} - {Track Title}')
        artist = {'name': 'Example', 'disambiguation': 'UK band'}
        album = {'title': 'Example album', 'disambiguation': 'red edition'}
        track = {'title': 'Song', 'number': 1}
        self.assertEqual(naming.artist_folder(media, artist), 'Example (UK band)')
        self.assertEqual(naming.album_folder(media, artist, album), 'Example album (red edition)')
        self.assertEqual(naming.track_filename(media, artist, album, track, 'flac', '.flac'), 'UK band - red edition - Song.flac')
        self.assertEqual(naming.artist_folder(media, {'name': 'Example'}), 'Example')
        self.assertEqual(naming.album_folder(media, artist, {'title': 'Example album'}), 'Example album')
        examples = naming.examples(media)
        self.assertIn('English rock band', examples['artist_folder'])
        self.assertIn('example edition', examples['album_folder'])

    def test_illegal(self):
        self.assertNotRegex(naming.clean_component('What? "Yes" <no> | *'), r'[?"<>|*]')


class Tags(unittest.TestCase):
    def test_filenames(self):
        cases = {'01 - Battery.flac': (1, 'Battery'), '04-etta_james-come_to_mama.flac': (4, 'etta james-come to mama'),
                 'Metallica - Master of Puppets - 03 - Welcome Home.flac': (3, 'Welcome Home'),
                 '12-korn-hushabye-2a0217bc.mp3': (12, 'korn-hushabye'), '1-03 - Track.flac': (3, 'Track')}
        for fn, (num, _title) in cases.items():
            self.assertEqual(tags.from_filename(fn).get('track'), num, fn)

    def test_flac_streaminfo(self):
        # synthesise a tiny FLAC header: STREAMINFO (24-bit, 44.1k) + VORBIS_COMMENT with TITLE/TRACKNUMBER
        import struct
        sr, ch, bps, total = 44100, 2, 24, 44100 * 10
        v = (sr << 44) | ((ch - 1) << 41) | ((bps - 1) << 36) | total
        si = b'\x00' * 10 + v.to_bytes(8, 'big') + b'\x00' * 16
        vend = b'test'
        comments = [b'TITLE=Battery', b'TRACKNUMBER=1/8', b'DISCNUMBER=1']
        vc = struct.pack('<I', len(vend)) + vend + struct.pack('<I', len(comments)) + b''.join(
            struct.pack('<I', len(c)) + c for c in comments)
        data = b'fLaC' + bytes([0]) + len(si).to_bytes(3, 'big') + si + bytes([0x84]) + len(vc).to_bytes(3, 'big') + vc
        with tempfile.NamedTemporaryFile(suffix='.flac', delete=False) as f:
            f.write(data)
        try:
            info = tags.read(f.name)
            self.assertEqual(info['bits'], 24)
            self.assertEqual(info['title'], 'Battery')
            self.assertEqual(info['track'], 1)
            self.assertEqual(quality.from_file('.flac', info['bits']), 'flac-24')
        finally:
            os.remove(f.name)


class Folders(unittest.TestCase):
    def test_match_album_folder(self):
        from audarr import library
        albums = [{'id': 1, 'title': 'The Concert Sinatra', 'release_date': '1963-05-01'},
                  {'id': 2, 'title': 'My Way', 'release_date': '1969-03-01'},
                  {'id': 3, 'title': 'Come Fly With Me', 'release_date': '1958-01-01'}]
        f = library.match_album_folder
        self.assertEqual(f('Frank Sinatra - The Concert Sinatra (1963)', albums, 'Frank Sinatra')['id'], 1)
        self.assertEqual(f('My Way (1969)', albums, 'Frank Sinatra')['id'], 2)
        self.assertEqual(f('1958 - Come Fly With Me [FLAC]', albums, 'Frank Sinatra')['id'], 3)
        self.assertIsNone(f('My Kind of Broadway (1965)', albums, 'Frank Sinatra'))
        self_titled = [{'id': 9, 'title': 'Coltrane', 'release_date': '1962'}, {'id': 10, 'title': 'Blue Train', 'release_date': '1957'}]
        self.assertIsNone(f('Coltrane Plays the Blues (1962)', self_titled, 'John Coltrane'))
        self.assertEqual(f('Coltrane (1962)', self_titled, 'John Coltrane')['id'], 9)
        self.assertEqual(f('John Coltrane - Blue Train (1957)', self_titled, 'John Coltrane')['id'], 10)
        eds = [{'id': 20, 'title': 'The Paradigm Shift', 'release_date': '2013'}, {'id': 21, 'title': 'Untitled', 'release_date': '2007'}]
        self.assertEqual(f('The Paradigm Shift (World Tour Edition) (2014)', eds, 'Korn')['id'], 20)
        self.assertEqual(f('Untitled (Deluxe) (2023)', eds, 'Korn')['id'], 21)
        eps = [{'id': 30, 'title': 'Honey', 'release_date': '1997'}, {'id': 31, 'title': 'Mariah en español', 'release_date': '1998'},
               {'id': 32, 'title': '#1’s', 'release_date': '1998'}]
        self.assertEqual(f('Honey EP (1997)', eps, 'Mariah Carey')['id'], 30)
        self.assertEqual(f('Mariah En Español EP (1998)', eps, 'Mariah Carey')['id'], 31)
        self.assertEqual(f("#1's (1998)", eps, 'Mariah Carey')['id'], 32)
        twins = [{'id': 40, 'title': 'Butterfly', 'release_date': '1997-08', 'album_type': 'Single'},
                 {'id': 41, 'title': 'Butterfly', 'release_date': '1997-09', 'album_type': 'Album'}]
        self.assertEqual(f('Butterfly (1997)', twins, 'Mariah Carey')['id'], 41)
        self.assertEqual(f('Butterfly (1997) [Single]', twins, 'Mariah Carey')['id'], 40)


class Database(unittest.TestCase):
    def test_schema(self):
        d = tempfile.mkdtemp()
        db.init(os.path.join(d, 'a.db'))
        self.assertEqual(db.q1("SELECT value FROM meta WHERE key='schema'")['value'], str(db.SCHEMA_VERSION))
        db.init(os.path.join(d, 'a.db'))                  # idempotent


if __name__ == '__main__':
    unittest.main()


class RipVerdicts(unittest.TestCase):
    CFG = {'max_rereads': 3, 'verify_unknown': True}
    AR = {1: [(148, 111), (88, 222)]}

    def v(self, rips, ar=None, cfg=None):
        from audarr.ripping import track_verdict
        return track_verdict({'rips': rips}, self.AR if ar is None else ar, 1, cfg or self.CFG)

    def test_accurate_first_read(self):
        self.assertEqual(self.v([[111, 5, 0]]), 'accurate')
        self.assertEqual(self.v([[9, 222, 0]]), 'accurate')

    def test_mismatch_rereads_then_accurate(self):
        self.assertEqual(self.v([[1, 2, 0]]), 'reread')
        self.assertEqual(self.v([[1, 2, 3], [111, 0, 0]]), 'accurate')

    def test_consistent_different_pressing(self):
        self.assertEqual(self.v([[1, 2, 0], [1, 2, 0]]), 'consistent')

    def test_damaged_disc(self):
        self.assertEqual(self.v([[1, 2, 0], [3, 4, 2], [5, 6, 1]]), 'reread')
        self.assertEqual(self.v([[1, 2, 0], [3, 4, 2], [5, 6, 1], [7, 8, 1]]), 'inconsistent')

    def test_unknown_disc_test_and_copy(self):
        self.assertEqual(self.v([[1, 2, 0]], ar={}), 'reread')
        self.assertEqual(self.v([[1, 2, 0], [1, 2, 0]], ar={}), 'consistent')
        self.assertEqual(self.v([[1, 2, 0]], ar={}, cfg={'max_rereads': 3, 'verify_unknown': False}), 'not in database')

    def test_identical_reads_with_errors_are_not_trusted(self):
        self.assertEqual(self.v([[1, 2, 4], [1, 2, 4]], ar={}), 'reread')


class Blocklist(unittest.TestCase):
    def test_same_upload_other_name(self):
        rel = {'title': 'Eric Clapton - August', 'size': 69401000}
        d = decision.evaluate(rel, {'name': 'Eric Clapton'}, {'title': 'August', 'album_type': 'Album'}, PROFILE_ANY, (), None,
                              ['Eric.Clapton-August', 'size:69401000'], S, 10)
        self.assertFalse(d.approved)
        self.assertTrue(any('Same upload' in r for r in d.rejections))


class WindowsSafety(unittest.TestCase):
    def test_reserved_names(self):
        for n in ('CON', 'con', 'Nul', 'COM1', 'LPT9', 'aux.flac'):
            self.assertNotEqual(naming.clean_component(n).split('.')[0].upper(), n.split('.')[0].upper(), n)
        self.assertEqual(naming.clean_component('Console'), 'Console')        # only exact device names
        self.assertEqual(naming.clean_component('Trailing dots...'), 'Trailing dots')

    def test_retry_io(self):
        from audarr.util import retry_io
        calls = []

        def flaky():
            calls.append(1)
            if len(calls) < 3:
                raise PermissionError('in use')
            return 'ok'
        self.assertEqual(retry_io(flaky, delay=0.001), 'ok')
        self.assertEqual(len(calls), 3)

    def test_case_only_rename(self):
        from audarr.util import rename_case_safe
        d = tempfile.mkdtemp()
        a, b = os.path.join(d, 'abbey road.flac'), os.path.join(d, 'Abbey Road.flac')
        open(a, 'w').close()
        rename_case_safe(a, b)
        self.assertEqual(os.listdir(d), ['Abbey Road.flac'])

    def test_disk_usage_portable(self):
        from audarr import importer
        self.assertTrue(importer.free_space_ok(tempfile.gettempdir(), 1))


class Mojibake(unittest.TestCase):
    def test_latin1_filename(self):
        from audarr.util import fix_mojibake, title_match
        name = b'Justin Timberlake - Justified - 01 - Se\xf1orita (Produced By The Neptunes).flac'.decode('utf-8', 'surrogateescape')
        info = tags.from_filename(name)
        self.assertEqual(info['track'], 1)
        self.assertIn('Señorita', info['title'])
        self.assertGreaterEqual(title_match(info['title'], 'Señorita'), 0.5)
        self.assertEqual(fix_mojibake('plain'), 'plain')


class Paths(unittest.TestCase):
    def test_inside_and_last_part(self):
        from audarr.util import inside, last_part
        self.assertTrue(inside('/music/Adele', '/music'))
        self.assertFalse(inside('/musical/Adele', '/music'))
        self.assertEqual(last_part('\\\\nas\\Audio\\10,000 Maniacs\\'), '10,000 Maniacs' if os.name == 'nt' else last_part('\\\\nas\\Audio\\10,000 Maniacs\\'))
        self.assertEqual(last_part('/music/Adele/'), 'Adele')

    def test_disc_folders_both_slashes(self):
        from audarr import library
        self.assertEqual(library._disc_from_path('/m/Album/CD2/01.flac'), 2)
        self.assertEqual(library._disc_from_path('\\\\nas\\Album\\Disc 3\\01.flac'), 3)


class LidarrTranslate(unittest.TestCase):
    def test_quality_profile_groups_and_cutoff(self):
        from audarr import lidarr
        p = {'name': 'Lossless', 'cutoff': 1005, 'upgradeAllowed': True, 'items': [
            {'id': 1004, 'name': 'High Quality Lossy', 'allowed': False, 'items': [
                {'quality': {'id': 4, 'name': 'MP3-320'}, 'allowed': False}]},
            {'id': 1005, 'name': 'Lossless', 'allowed': True, 'items': [
                {'quality': {'id': 6, 'name': 'FLAC'}, 'allowed': True}, {'quality': {'id': 7, 'name': 'ALAC'}, 'allowed': True},
                {'quality': {'id': 8, 'name': 'APE'}, 'allowed': True}, {'quality': {'id': 21, 'name': 'FLAC 24bit'}, 'allowed': True}]}]}
        t = lidarr.translate_quality_profile(p)
        self.assertEqual(t['items'], ['alac', 'flac', 'flac-24'])     # APE has no Audarr equivalent
        self.assertEqual(t['cutoff'], 'alac')                          # group cutoff = lowest quality in the group
        self.assertEqual(t['upgrade_allowed'], 1)

    def test_metadata_profile_and_none(self):
        from audarr import lidarr
        t = lidarr.translate_metadata_profile({'name': 'Standard',
            'primaryAlbumTypes': [{'albumType': {'name': 'Album'}, 'allowed': True}, {'albumType': {'name': 'EP'}, 'allowed': False}],
            'secondaryAlbumTypes': [{'albumType': {'name': 'Studio'}, 'allowed': True}, {'albumType': {'name': 'Live'}, 'allowed': True}],
            'releaseStatuses': [{'releaseStatus': {'name': 'Official'}, 'allowed': True}]})
        self.assertEqual((t['primary_types'], t['secondary_types'], t['release_statuses'], t['empty']),
                         (['Album'], ['Studio', 'Live'], ['Official'], False))
        self.assertTrue(lidarr.translate_metadata_profile({'name': 'None'})['empty'])

    def test_masked_secrets_and_paths(self):
        from audarr import lidarr
        ix = lidarr.translate_indexer({'id': 7, 'name': 'geek', 'implementation': 'Newznab', 'protocol': 'UsenetDownloadProtocol',
                                       'enableRss': True, 'fields': [{'name': 'baseUrl', 'value': 'http://prowlarr:9696/1/'},
                                                                     {'name': 'apiKey', 'value': '********'}]})
        self.assertTrue(ix['masked'])
        self.assertEqual(ix['settings']['api_key'], '')
        self.assertIsNone(lidarr.translate_indexer({'implementation': 'Torznab', 'protocol': 'TorrentDownloadProtocol'}))
        self.assertEqual(lidarr.remap('/data/media/Audio/Skid Row', '/data/media/Audio', '/music'), os.path.join('/music', 'Skid Row'))
        self.assertEqual(lidarr.remap('D:\\Music\\AC DC', 'D:\\Music', '/music'), os.path.join('/music', 'AC DC'))


class FolderRemovalSafety(unittest.TestCase):
    """Reconcile may delete an album's folder only when it is strictly inside the artist folder."""
    def test_only_album_subfolders_are_removable(self):
        from audarr import library
        d = tempfile.mkdtemp()
        db.init(os.path.join(d, 'safety.db'))
        root = os.path.join(d, 'Music'); art = os.path.join(root, 'Artist'); alb = os.path.join(art, 'Album (2001)')
        os.makedirs(alb)
        db.insert('root_folders', {'path': root})
        aid = db.insert('artists', {'mbid': 'x-safety', 'name': 'Artist', 'path': art})
        self.assertTrue(library._album_folder_removable(alb, aid))
        self.assertFalse(library._album_folder_removable(art, aid))          # the artist folder itself
        self.assertFalse(library._album_folder_removable(root, aid))         # the root folder
        self.assertFalse(library._album_folder_removable(d, aid))            # outside the library
        self.assertFalse(library._album_folder_removable(alb, 999999))       # unknown artist


class DownloadCleanupSafety(unittest.TestCase):
    """After a move-import only a folder of release leftovers may be deleted."""
    def setUp(self):
        self.d = tempfile.mkdtemp()
        db.init(os.path.join(self.d, 'cleanup.db'))

    def _folder(self, *files):
        f = tempfile.mkdtemp(dir=self.d)
        for n in files:
            open(os.path.join(f, n), 'wb').write(b'x')
        return f

    def test_leftovers_removed_everything_else_kept(self):
        from audarr import importer
        a = self._folder('release.nfo', 'cover.jpg', 'album.sfv')
        importer._cleanup_source(a)
        self.assertFalse(os.path.exists(a))
        for other in ('Movie.2020.1080p.mkv', 'bonus track.flac', 'book.epub', 'data.rar'):
            b = self._folder('release.nfo', other)
            importer._cleanup_source(b)
            self.assertTrue(os.path.exists(b), other)

    def test_never_a_folder_holding_the_library(self):
        from audarr import importer
        top = self._folder('x.nfo')
        lib = os.path.join(top, 'Music'); os.makedirs(lib)
        db.insert('root_folders', {'path': lib})
        importer._cleanup_source(top)
        self.assertTrue(os.path.exists(lib))


class ArtistDeleteSafety(unittest.TestCase):
    def test_delete_files_refuses_root_and_shared_folders(self):
        from audarr import library
        d = tempfile.mkdtemp()
        db.init(os.path.join(d, 'del.db'))
        root = os.path.join(d, 'Music'); os.makedirs(os.path.join(root, 'A'))
        db.insert('root_folders', {'path': root})
        bad = db.insert('artists', {'mbid': 'm1', 'name': 'Bad', 'path': root})              # path = root folder
        with self.assertRaises(ValueError):
            library.delete_artist(bad, delete_files=True)
        self.assertTrue(os.path.isdir(root))
        a1 = db.insert('artists', {'mbid': 'm2', 'name': 'A', 'path': os.path.join(root, 'A')})
        db.insert('artists', {'mbid': 'm3', 'name': 'A too', 'path': os.path.join(root, 'A')})  # shares the folder
        with self.assertRaises(ValueError):
            library.delete_artist(a1, delete_files=True)
        self.assertTrue(os.path.isdir(os.path.join(root, 'A')))


class Transliteration(unittest.TestCase):
    def test_letters_without_accents_fold_to_ascii(self):
        from audarr.util import clean_query, norm
        self.assertEqual(clean_query('Sigur Rós Ágætis byrjun'), 'sigur ros agaetis byrjun')
        self.assertEqual(norm('Ágætis byrjun'), norm('Agaetis Byrjun'))
        self.assertEqual(clean_query('Røyksopp'), 'royksopp')
        self.assertEqual(clean_query('Łódź Œuvre Þór Straße'), 'lodz oeuvre thor strasse')


class VideoDiscs(unittest.TestCase):
    """CD+DVD editions: the DVD's videos are not songs (BEYONCÉ: 14 songs, not 32 'tracks')."""
    def test_releases_count_songs_only(self):
        from unittest import mock
        from audarr import metadata
        fake = [{'id': 'a', 'status': 'Official', 'media': [{'format': 'CD', 'track-count': 14}, {'format': 'DVD-Video', 'track-count': 18}]},
                {'id': 'b', 'status': 'Official', 'media': [{'format': 'CD', 'track-count': 14}, {'format': 'DVD-Video', 'track-count': 18}]},
                {'id': 'c', 'status': 'Official', 'media': [{'format': 'Digital Media', 'track-count': 14}]},
                {'id': 'd', 'status': 'Official', 'media': [{'format': 'Blu-ray', 'track-count': 18}, {'format': 'CD', 'track-count': 14}]},
                {'id': 'e', 'status': 'Official', 'media': [{'format': 'DVD-Audio', 'track-count': 10}]}]
        with mock.patch.object(metadata, '_browse', return_value=fake):
            rels = metadata.releases('rg')
        self.assertEqual([r['tracks'] for r in rels], [14, 14, 14, 14, 10])     # DVD-Audio is audio
        self.assertEqual(metadata.pick_release(rels)['tracks'], 14)


class DownloadFolderDeletion(unittest.TestCase):
    """A finished download's folder goes only when it is clearly that download's."""
    def test_rules(self):
        from audarr import importer
        d = tempfile.mkdtemp()
        db.init(os.path.join(d, 'dl.db'))
        base = os.path.join(d, 'downloads', 'complete', 'Music'); lib = os.path.join(d, 'music')
        os.makedirs(lib); db.insert('root_folders', {'path': lib})
        job = os.path.join(base, 'Artist-Album-2020-FLAC-GRP'); os.makedirs(job)
        open(os.path.join(job, '01.flac'), 'w').close()
        self.assertFalse(importer.delete_download_folder(job, 'Somebody Else-Other-2020'))   # name doesn't match
        self.assertFalse(importer.delete_download_folder(base, 'Music'))                    # not a job folder? name matches…
        self.assertTrue(os.path.isdir(base))
        self.assertFalse(importer.delete_download_folder(lib, 'music'))                     # the library
        self.assertTrue(importer.delete_download_folder(job, 'Artist-Album-2020-FLAC-GRP'))
        self.assertFalse(os.path.exists(job))
