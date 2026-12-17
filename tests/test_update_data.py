"""Offline tests for scripts/update_data.py: every network call is answered by a fake."""
import json
import os
import shutil
import sys
import tempfile
import unittest
import urllib.error
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'scripts'))
import update_data as u  # noqa: E402

NY = u.NY
# A fixed starting point (the data as first published on 2026-12-12), so the tests do not
# depend on whatever the scheduled runs have written to data/ since.
SEED = {
    'market.json': {"asOf": "2026-12-09", "pT": 349.02, "pS": 137.98, "quote": {"kind": "close", "at": "2026-12-09T21:00:00Z"}, "nT": 3952757946, "nS": 13581063709, "sharesAsOf": "2026-10-15", "sharesNote": "두 회사 3분기 보고서(10-Q) 표지, SPCX는 Class A·B 합계", "shares": {"T": {"asOf": "2026-10-15", "form": "10-Q"}, "S": {"asOf": "2026-10-15", "form": "10-Q"}}, "updatedAt": "2026-12-10T02:05:52Z", "src": "TSLA: Yahoo Finance / SPCX: Massive (12/9 종가)", "lastRun": {"at": "2026-12-10T02:05:52Z", "ok": True, "note": ""}},
    'history.json': [["2026-10-19", 368.06, 147.96], ["2026-10-20", 373.71, 147.79], ["2026-10-21", 386.47, 159.31], ["2026-10-22", 374.58, 144.75], ["2026-10-23", 372.22, 147.49], ["2026-10-26", 391.62, 146.9], ["2026-10-27", 407.46, 148.58], ["2026-10-28", 404.22, 145.23], ["2026-10-29", 403.3, 143.89], ["2026-10-30", 399.81, 134.72], ["2026-11-02", 403.82, 136.37], ["2026-11-03", 398.5, 141.31], ["2026-11-04", 385.19, 135.92], ["2026-11-05", 343.69, 123.62], ["2026-11-06", 358.22, 134.27], ["2026-11-09", 378.05, 142.07], ["2026-11-10", 379.78, 143.09], ["2026-11-11", 390.84, 139.75], ["2026-11-12", 397.45, 139.94], ["2026-11-13", 390.22, 139.11], ["2026-11-16", 379.74, 137.36], ["2026-11-17", 380.11, 141.7], ["2026-11-18", 383.72, 143.5], ["2026-11-19", 374.41, 138.43], ["2026-11-20", 345.82, 127.79], ["2026-11-23", 385.46, 133.35], ["2026-11-24", 384.68, 125.81], ["2026-11-25", 380.14, 127.44], ["2026-11-27", 400.0, 133.59], ["2026-11-30", 413.73, 137.92], ["2026-12-01", 424.46, 137.5], ["2026-12-02", 424.59, 139.87], ["2026-12-03", 424.76, 138.74], ["2026-12-04", 410.65, 132.01], ["2026-12-07", 368.12, 128.2], ["2026-12-08", 364.7, 135.13], ["2026-12-09", 349.02, 137.98]],
    'news.json': {"at": "2026-12-10T07:33:14Z", "items": [{"date": "2026-12-07", "source": "Tesla 8-K (SEC)", "title": "테슬라 공시: 스페이스X와 합병 논의 종료", "url": "https://www.sec.gov/Archives/edgar/data/0001318605/000162828026077532/tsla-20261207.htm"}, {"date": "2026-12-07", "source": "CNBC", "title": "스페이스X·테슬라, 가치평가 이견으로 합병 협상 종료", "url": "https://www.cnbc.com/2026/12/07/spacex-and-tesla-terminate-merger-talks.html"}, {"date": "2026-12-07", "source": "Fox Business", "title": "협상 종료 소식에 테슬라 주가 9% 넘게 급락", "url": "https://www.foxbusiness.com/markets/tesla-spacex-end-talks-combine-companies-over-core-disagreement"}, {"date": "2026-12-07", "source": "IBTimes", "title": "테슬라 주가, 합병 기대가 커지기 전인 10월 20일 수준으로", "url": "https://www.ibtimes.com.au/tesla-shares-plunge-spacex-merger-talks-end-1879986"}]},
    'deal.json': {"status": "terminated", "ratio": None, "date": "2026-12-07", "note": "12/7 테슬라 8-K·스페이스X 공식 발표: 가치평가 등 조건 합의 실패로 합병 협상 종료, 양사 특별위원회 해산"},
}


def ts(y, m, d, h=9, mi=30):
    return int(datetime(y, m, d, h, mi, tzinfo=NY).timestamp())


def yahoo(sym, closes, price=None, price_time=None):
    """A chart result: closes is [(date, close)], dated at the 09:30 open like Yahoo's daily bars."""
    t = [ts(*map(int, d.split('-'))) for d, _ in closes]
    meta = {'symbol': sym, 'regularMarketPrice': price if price is not None else closes[-1][1],
            'regularMarketTime': price_time if price_time is not None else t[-1]}
    return json.dumps({'chart': {'result': [{'meta': meta, 'timestamp': t,
                                             'indicators': {'quote': [{'close': [c for _, c in closes]}]}}], 'error': None}}).encode()


def yahoo_intraday(sym, bars):
    return json.dumps({'chart': {'result': [{'meta': {'symbol': sym}, 'timestamp': [b[0] for b in bars],
                                             'indicators': {'quote': [{'close': [b[1] for b in bars]}]}}]}}).encode()


def rss(items):
    body = ''.join(
        f'<item><title>{t}</title><link>{l}</link><pubDate>{p}</pubDate><source url="https://x.example">{s}</source></item>'
        for t, l, p, s in items)
    return f'<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel><title>t</title>{body}</channel></rss>'.encode()


def cnbc(rows):
    return json.dumps({'FormattedQuoteResult': {'FormattedQuote': rows}}).encode()


class FakeNet:
    def __init__(self, routes):
        self.routes = routes
        self.calls = []

    def __call__(self, url, headers=None, timeout=20, browser=True):
        self.calls.append(url)
        for pat, resp in self.routes:
            if pat in url:
                if isinstance(resp, Exception):
                    raise resp
                return resp
        raise urllib.error.URLError('no route for ' + url)


DOWN = urllib.error.HTTPError('u', 429, 'Too Many Requests', {}, None)
WEEK_T = [('2026-12-07', 368.12), ('2026-12-08', 364.70), ('2026-12-09', 349.02), ('2026-12-10', 352.10), ('2026-12-11', 355.55)]
WEEK_S = [('2026-12-07', 128.20), ('2026-12-08', 135.13), ('2026-12-09', 137.98), ('2026-12-10', 138.50), ('2026-12-11', 140.20)]
NEWS_KO = rss([
    ('테슬라·스페이스X 합병 무산 이후 주가는 - 한국경제', 'https://news.google.com/rss/articles/A1', 'Fri, 11 Dec 2026 01:00:00 GMT', '한국경제'),
    ('머스크, 합병 재추진 가능성 일축 - 연합뉴스', 'https://news.google.com/rss/articles/A2', 'Thu, 10 Dec 2026 03:00:00 GMT', '연합뉴스'),
    ('오래된 테슬라 기사 - 옛날신문', 'https://news.google.com/rss/articles/OLD', 'Mon, 02 Nov 2026 03:00:00 GMT', '옛날신문'),
    ('관계없는 기사 - 어딘가', 'https://news.google.com/rss/articles/X', 'Thu, 10 Dec 2026 03:00:00 GMT', '어딘가'),
])
NEWS_EN = rss([
    ('Tesla and SpaceX end merger talks &amp; shares slide - CNBC', 'https://news.google.com/rss/articles/B1', 'Mon, 07 Dec 2026 21:15:00 GMT', 'CNBC'),
    ('Tesla SpaceX merger: what next - Reuters', 'http://insecure.example/x', 'Tue, 08 Dec 2026 12:00:00 GMT', 'Reuters'),
    ('테슬라·스페이스X 합병 무산 이후 주가는', 'https://news.google.com/rss/articles/DUP', 'Fri, 11 Dec 2026 02:00:00 GMT', 'Copy'),
])


def routes(t_daily=WEEK_T, s_daily=WEEK_S, t_meta=None, s_meta=None, t_intra=None, s_intra=None, news=True, extra=()):
    r = list(extra)
    r += [('chart/TSLA?range=1mo', yahoo('TSLA', t_daily, *(t_meta or ()))),
          ('chart/SPCX?range=1mo', yahoo('SPCX', s_daily, *(s_meta or ())))]
    if t_intra is not None:
        r.append(('chart/TSLA?range=1d', yahoo_intraday('TSLA', t_intra)))
    if s_intra is not None:
        r.append(('chart/SPCX?range=1d', yahoo_intraday('SPCX', s_intra)))
    if news:
        r += [('q=%ED%85%8C', NEWS_KO), ('q=Tesla', NEWS_EN)]
    return r


class UpdaterTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        fmt = {'market.json': u.market_text, 'history.json': u.history_text, 'news.json': u.news_text,
               'deal.json': lambda o: json.dumps(o, ensure_ascii=False, indent=2) + '\n'}
        for name, obj in SEED.items():  # written the way the updater writes them
            with open(os.path.join(self.dir, name), 'w', encoding='utf-8') as f:
                f.write(fmt[name](obj))
        u.DATA_DIR = self.dir
        self.real_get = u.http_get
        os.environ.pop('FORCE_SHARES', None)

    def tearDown(self):
        u.http_get = self.real_get
        shutil.rmtree(self.dir)

    def run_at(self, iso, net):
        u.http_get = net
        self.log = []
        return u.run(datetime.fromisoformat(iso.replace('Z', '+00:00')), log=self.log.append)

    def read(self, name):
        with open(os.path.join(self.dir, name), encoding='utf-8') as f:
            return json.load(f)

    # -- market hours
    def test_market_state_and_summer_time(self):
        st = lambda s: u.market_state(datetime.fromisoformat(s))[0]
        self.assertEqual(st('2026-12-14T08:59:00+00:00'), 'closed')   # 03:59 EST
        self.assertEqual(st('2026-12-14T09:00:00+00:00'), 'pre')      # 04:00 EST
        self.assertEqual(st('2026-12-14T14:30:00+00:00'), 'live')     # 09:30 EST
        self.assertEqual(st('2026-12-14T21:30:00+00:00'), 'post')     # 16:30 EST
        self.assertEqual(st('2026-12-15T01:00:00+00:00'), 'closed')   # 20:00 EST
        self.assertEqual(st('2027-03-15T08:00:00+00:00'), 'pre')      # 04:00 EDT
        self.assertEqual(st('2027-03-15T13:30:00+00:00'), 'live')     # 09:30 EDT
        self.assertEqual(st('2026-12-12T15:00:00+00:00'), 'closed')   # Saturday
        self.assertEqual(st('2026-12-25T15:00:00+00:00'), 'closed')   # Christmas
        self.assertEqual(st('2026-12-24T18:30:00+00:00'), 'post')     # 13:30 on an early-close day
        last = lambda s: u.last_completed_session(datetime.fromisoformat(s)).isoformat()
        self.assertEqual(last('2026-12-12T15:00:00+00:00'), '2026-12-11')
        self.assertEqual(last('2026-12-14T21:10:00+00:00'), '2026-12-11')  # 16:10, close not settled
        self.assertEqual(last('2026-12-14T21:25:00+00:00'), '2026-12-14')
        self.assertEqual(last('2026-12-25T15:00:00+00:00'), '2026-12-24')
        self.assertEqual(last('2026-11-27T15:00:00+00:00'), '2026-11-25')  # Thanksgiving Friday, before its 13:00 close

    # -- closes on a Saturday, then a second run that finds nothing new
    def test_weekend_close_and_idempotent(self):
        changed = self.run_at('2026-12-12T09:10:00Z', FakeNet(routes()))
        self.assertEqual(sorted(changed), ['history', 'market', 'news'])
        m = self.read('market.json')
        self.assertEqual((m['asOf'], m['pT'], m['pS']), ('2026-12-11', 355.55, 140.2))
        self.assertEqual(m['quote'], {'kind': 'close', 'at': '2026-12-11T21:00:00Z'})
        self.assertEqual(m['src'], 'Yahoo Finance')
        self.assertEqual(m['lastRun'], {'at': '2026-12-12T09:10:00Z', 'ok': True, 'note': ''})
        self.assertEqual(m['updatedAt'], '2026-12-12T09:10:00Z')
        self.assertEqual((m['nT'], m['nS']), (3952757946, 13581063709))
        h = self.read('history.json')
        self.assertEqual(h[-2:], [['2026-12-10', 352.1, 138.5], ['2026-12-11', 355.55, 140.2]])
        self.assertEqual(len(h), 39)
        self.assertEqual(self.run_at('2026-12-12T12:17:00Z', FakeNet(routes())), [])

    # -- regular session: live price, and today's unfinished bar stays out of the history
    def test_live_session(self):
        now = datetime(2026, 12, 14, 10, 0, tzinfo=NY)
        t = WEEK_T + [('2026-12-14', 360.40)]
        s = WEEK_S + [('2026-12-14', 141.10)]
        net = FakeNet(routes(t, s, t_meta=(360.40, int(now.timestamp()) - 60), s_meta=(141.10, int(now.timestamp()) - 90)))
        self.run_at(now.astimezone(timezone.utc).isoformat(), net)
        m = self.read('market.json')
        self.assertEqual((m['quote']['kind'], m['asOf'], m['pT'], m['pS']), ('live', '2026-12-14', 360.4, 141.1))
        self.assertEqual(m['quote']['at'], '2026-12-14T14:59:00Z')
        self.assertNotIn('2026-12-14', [r[0] for r in self.read('history.json')])

    def test_live_but_stale_uses_last_close(self):
        now = datetime(2026, 12, 14, 10, 0, tzinfo=NY)
        old = int(now.timestamp()) - 40 * 60
        net = FakeNet(routes(t_meta=(360.40, old), s_meta=(141.10, old)))
        self.run_at(now.astimezone(timezone.utc).isoformat(), net)
        m = self.read('market.json')
        self.assertEqual((m['quote']['kind'], m['asOf'], m['pT']), ('close', '2026-12-11', 355.55))

    # -- extended hours
    def test_premarket_both_and_one_missing(self):
        now = datetime(2026, 12, 14, 5, 0, tzinfo=NY)
        bars_t = [(ts(2026, 12, 11, 19, 59), 356.0), (ts(2026, 12, 14, 4, 55), 357.25)]
        bars_s = [(ts(2026, 12, 14, 4, 40), 140.9)]
        self.run_at(now.astimezone(timezone.utc).isoformat(), FakeNet(routes(t_intra=bars_t, s_intra=bars_s)))
        m = self.read('market.json')
        self.assertEqual((m['quote']['kind'], m['asOf'], m['pT'], m['pS']), ('pre', '2026-12-14', 357.25, 140.9))
        self.assertEqual(m['quote']['at'], '2026-12-14T09:55:00Z')
        # SPCX without a pre-market trade (fresh data folder): both fall back to Friday's close
        self.tearDown(); self.setUp()
        self.run_at(now.astimezone(timezone.utc).isoformat(), FakeNet(routes(t_intra=bars_t, s_intra=[(ts(2026, 12, 11, 19, 30), 140.5)])))
        m = self.read('market.json')
        self.assertEqual((m['quote']['kind'], m['asOf'], m['pT'], m['pS']), ('close', '2026-12-11', 355.55, 140.2))
        # A newer pre-market quote is not replaced by an older close when a later run cannot get both
        self.run_at(now.astimezone(timezone.utc).isoformat(), FakeNet(routes(t_intra=bars_t, s_intra=bars_s)))
        self.run_at((now + timedelta(minutes=30)).astimezone(timezone.utc).isoformat(), FakeNet(routes(t_intra=bars_t, s_intra=[])))
        self.assertEqual(self.read('market.json')['quote']['kind'], 'pre')

    def test_after_hours_adds_the_finished_session(self):
        now = datetime(2026, 12, 14, 17, 30, tzinfo=NY)
        t = WEEK_T + [('2026-12-14', 361.00)]
        s = WEEK_S + [('2026-12-14', 141.50)]
        net = FakeNet(routes(t, s, t_intra=[(ts(2026, 12, 14, 17, 20), 362.10)], s_intra=[(ts(2026, 12, 14, 17, 5), 141.75)]))
        self.run_at(now.astimezone(timezone.utc).isoformat(), net)
        m = self.read('market.json')
        self.assertEqual((m['quote']['kind'], m['pT'], m['pS']), ('post', 362.1, 141.75))
        self.assertEqual(self.read('history.json')[-1], ['2026-12-14', 361.0, 141.5])

    # -- fallbacks and failures
    def test_cnbc_when_yahoo_is_down(self):
        now = datetime(2026, 12, 14, 11, 0, tzinfo=NY)
        stamp = (now - timedelta(minutes=2)).strftime('%Y-%m-%dT%H:%M:%S.000%z')
        rows = [{'symbol': 'TSLA', 'last': '358.20', 'last_time': stamp, 'previous_day_closing': '355.55'},
                {'symbol': 'SPCX', 'last': '140.80', 'last_time': stamp, 'previous_day_closing': '140.20'}]
        net = FakeNet([('finance.yahoo.com', DOWN), ('quote.cnbc.com', cnbc(rows)), ('q=%ED%85%8C', NEWS_KO), ('q=Tesla', NEWS_EN)])
        self.run_at(now.astimezone(timezone.utc).isoformat(), net)
        m = self.read('market.json')
        self.assertEqual((m['quote']['kind'], m['pT'], m['pS'], m['src']), ('live', 358.2, 140.8, 'CNBC'))
        self.assertEqual(self.read('history.json')[-1], ['2026-12-11', 355.55, 140.2])

    def test_failure_reported_once_then_recovery(self):
        down = FakeNet([('finance.yahoo.com', DOWN), ('quote.cnbc.com', DOWN), ('news.google.com', DOWN)])
        self.assertEqual(self.run_at('2026-12-12T09:10:00Z', down), ['market'])
        m = self.read('market.json')
        self.assertEqual(m['lastRun'], {'at': '2026-12-12T09:10:00Z', 'ok': False, 'note': '시세를 받지 못함'})
        self.assertEqual((m['asOf'], m['pT']), ('2026-12-09', 349.02))
        self.assertEqual(self.run_at('2026-12-12T12:17:00Z', down), [])
        self.run_at('2026-12-12T15:17:00Z', FakeNet(routes()))
        m = self.read('market.json')
        self.assertTrue(m['lastRun']['ok'])
        self.assertEqual(m['asOf'], '2026-12-11')

    def test_garbage_price_is_refused(self):
        bad = [(d, c * 10) for d, c in WEEK_T]
        net = FakeNet(routes(bad, WEEK_S, extra=[('quote.cnbc.com', DOWN)]))
        self.run_at('2026-12-12T09:10:00Z', net)
        m = self.read('market.json')
        self.assertEqual((m['pT'], m['lastRun']['ok']), (349.02, False))
        self.assertTrue(any('implausible' in line for line in self.log))

    def test_older_close_never_replaces_newer_quote(self):
        self.run_at('2026-12-12T09:10:00Z', FakeNet(routes()))
        net = FakeNet(routes(WEEK_T[:-1], WEEK_S[:-1]))  # a lagging source that stops at 12/10
        self.run_at('2026-12-12T12:17:00Z', net)
        self.assertEqual(self.read('market.json')['asOf'], '2026-12-11')

    def test_history_correction_and_garbage_row(self):
        rows = [['2026-12-08', 364.7, 135.13], ['2026-12-09', 350.02, 137.98]]
        new = [('2026-12-09', 349.02, 137.98), ('2026-12-10', 3521.0, 138.5)]
        self.assertEqual(u.merge_history(rows, new), [['2026-12-08', 364.7, 135.13], ['2026-12-09', 349.02, 137.98]])

    # -- share counts
    def test_shares_once_a_day_with_sanity_check(self):
        sec_t = json.dumps({'units': {'shares': [
            {'end': '2026-10-15', 'val': 3952757946, 'accn': 'a1', 'form': '10-Q', 'filed': '2026-10-22'},
            {'end': '2026-12-01', 'val': 3960000000, 'accn': 'a2', 'form': '10-Q', 'filed': '2026-12-05'}]}}).encode()
        sec_s = json.dumps({'units': {'shares': [
            {'end': '2026-12-01', 'val': 8246541218, 'accn': 'b2', 'form': '10-Q', 'filed': '2026-12-05'}]}}).encode()
        extra = [('CIK0001318605', sec_t), ('CIK0001181412', sec_s)]
        net = FakeNet(routes(extra=extra))
        self.run_at('2026-12-14T11:10:00Z', net)  # 06:10 New York: not the daily check
        self.assertFalse(any('sec.gov' in c for c in net.calls))
        net = FakeNet(routes(extra=extra))
        self.run_at('2026-12-14T12:10:00Z', net)  # 07:10 New York
        m = self.read('market.json')
        self.assertEqual((m['nT'], m['nS']), (3960000000, 13581063709))
        self.assertEqual(m['sharesAsOf'], '2026-10-15')
        self.assertEqual(m['sharesNote'], 'TSLA 2026-12-01 10-Q, SPCX 2026-10-15 10-Q 표지 기준(SEC EDGAR)')
        self.assertTrue(any('looks wrong' in line for line in self.log))

    # -- news
    def test_news_parsing(self):
        self.run_at('2026-12-12T09:10:00Z', FakeNet(routes()))
        n = self.read('news.json')
        self.assertEqual(n['at'], '2026-12-12T09:10:00Z')
        got = [(i['date'], i['source'], i['title'], i['url']) for i in n['items']]
        self.assertEqual(got, [
            ('2026-12-11', '한국경제', '테슬라·스페이스X 합병 무산 이후 주가는', 'https://news.google.com/rss/articles/A1'),
            ('2026-12-10', '연합뉴스', '머스크, 합병 재추진 가능성 일축', 'https://news.google.com/rss/articles/A2'),
            ('2026-12-08', 'CNBC', 'Tesla and SpaceX end merger talks & shares slide', 'https://news.google.com/rss/articles/B1'),
        ])

    def test_only_the_newest_five_and_no_summary(self):
        when = lambda d, h: f'{["Mon","Tue","Wed","Thu","Fri","Sat","Sun"][datetime(2026, 12, d).weekday()]}, {d:02d} Dec 2026 {h:02d}:00:00 GMT'
        # feed order is Google's relevance order: the oldest stories come first
        ko = rss([(f'테슬라 소식 {d}일 - 매체{d}', f'https://news.google.com/rss/articles/K{d}', when(d, 3), f'매체{d}') for d in (5, 6, 7, 8)])
        en = rss([(f'Tesla SpaceX update {d} - Wire', f'https://news.google.com/rss/articles/E{d}', when(d, 15), 'Wire') for d in (9, 4, 11, 10)])
        self.run_at('2026-12-12T09:10:00Z', FakeNet(routes(extra=[('q=%ED%85%8C', ko), ('q=Tesla', en)], news=False)))
        items = self.read('news.json')['items']
        self.assertEqual([i['url'][-3:] for i in items], ['E11', 'E10', '/E9', '/K8', '/K7'])
        self.assertTrue(all(set(i) == {'date', 'source', 'title', 'url'} for i in items))

    def test_news_kept_when_feeds_fail(self):
        before = self.read('news.json')
        self.run_at('2026-12-12T09:10:00Z', FakeNet(routes(news=False)))
        self.assertEqual(self.read('news.json'), before)

    def test_files_stay_valid_json(self):
        self.run_at('2026-12-12T09:10:00Z', FakeNet(routes()))
        for f in ('market.json', 'history.json', 'news.json', 'deal.json'):
            self.read(f)
        self.assertEqual(self.read('deal.json')['status'], 'terminated')


if __name__ == '__main__':
    unittest.main(verbosity=2)
