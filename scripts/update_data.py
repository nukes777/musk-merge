#!/usr/bin/env python3
"""Refresh the data files behind the TSLA x SPCX exchange-ratio calculator.

GitHub Actions runs this on a schedule (see .github/workflows/update-data.yml).
It uses free public sources only, so it needs no API key and no Claude usage:

  prices   Yahoo Finance chart API, or CNBC's quote service if Yahoo fails
  shares   SEC EDGAR company facts (cover-page share counts), once a day
  news     Google News RSS search, in Korean and English

Files in data/:
  market.json   latest quote, share counts and the last run       (written here)
  history.json  regular-session closes [[date, TSLA, SPCX], ...]   (written here)
  news.json     {at, items: [{date, source, title, summary, url}]} (written here)
  deal.json     merger status, edited by hand                      (never written here)

A file is rewritten only when its content changes, so a run that finds nothing
new leaves no commit behind.
"""
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from zoneinfo import ZoneInfo

try:  # a browser-like TLS handshake, which Yahoo tolerates better than plain urllib
    from curl_cffi import requests as _browser
except Exception:  # pragma: no cover - optional
    _browser = None

NY = ZoneInfo('America/New_York')
SEOUL = ZoneInfo('Asia/Seoul')
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.environ.get('DATA_DIR') or os.path.join(ROOT, 'data')
SYMS = {'T': 'TSLA', 'S': 'SPCX'}
SEC_CIK = {'T': '0001318605', 'S': '0001181412'}
UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36')

# NYSE full-day closures and 1 p.m. early closes.
NYSE_HOLIDAYS = {
    '2026-01-01', '2026-01-19', '2026-02-16', '2026-04-03', '2026-05-25', '2026-06-19',
    '2026-07-03', '2026-09-07', '2026-11-26', '2026-12-25',
    '2027-01-01', '2027-01-18', '2027-02-15', '2027-03-26', '2027-05-31', '2027-06-18',
    '2027-07-05', '2027-09-06', '2027-11-25', '2027-12-24',
    '2028-01-17', '2028-02-21', '2028-04-14', '2028-05-29', '2028-06-19', '2028-07-04',
    '2028-09-04', '2028-11-23', '2028-12-25',
}
EARLY_CLOSE = {'2026-11-27', '2026-12-24', '2027-11-26', '2028-07-03', '2028-11-24'}

NEWS_FEEDS = [  # (query, language params, how many of the most relevant items to keep)
    ('테슬라 스페이스X 합병 when:14d', {'hl': 'ko', 'gl': 'KR', 'ceid': 'KR:ko'}, 4),
    ('Tesla SpaceX merger when:14d', {'hl': 'en-US', 'gl': 'US', 'ceid': 'US:en'}, 4),
]
NEWS_WORDS = ('테슬라', '스페이스', 'tesla', 'spacex', 'space x', '머스크', 'musk', 'tsla', 'spcx')


class SourceError(Exception):
    pass


# ---------------------------------------------------------------- http
def http_get(url, headers=None, timeout=20, browser=True):
    h = {'User-Agent': UA, 'Accept': '*/*', 'Accept-Language': 'en-US,en;q=0.9'}
    if headers:
        h.update(headers)
    if browser and _browser is not None:
        try:
            r = _browser.get(url, headers=h, timeout=timeout, impersonate='chrome')
            if r.status_code == 200:
                return r.content
        except Exception:
            pass  # fall back to urllib below
    req = urllib.request.Request(url, headers=h)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


# ---------------------------------------------------------------- calendar
def is_trading_day(d):
    return d.weekday() < 5 and d.isoformat() not in NYSE_HOLIDAYS


def session_times(d):
    """Pre-market start, open, close and after-hours end of day d, New York time."""
    early = d.isoformat() in EARLY_CLOSE
    at = lambda h, m=0: datetime(d.year, d.month, d.day, h, m, tzinfo=NY)
    return at(4), at(9, 30), at(13 if early else 16), at(17 if early else 20)


def market_state(now):
    t = now.astimezone(NY)
    d = t.date()
    if not is_trading_day(d):
        return 'closed', d
    pre, op, cl, post = session_times(d)
    if pre <= t < op:
        return 'pre', d
    if op <= t < cl:
        return 'live', d
    if cl <= t < post:
        return 'post', d
    return 'closed', d


def prev_trading_day(d):
    d -= timedelta(days=1)
    while not is_trading_day(d):
        d -= timedelta(days=1)
    return d


def last_completed_session(now):
    """The latest session whose close was at least 20 minutes ago."""
    t = now.astimezone(NY)
    d = t.date()
    if is_trading_day(d) and t >= session_times(d)[2] + timedelta(minutes=20):
        return d
    return prev_trading_day(d)


def iso(ts):
    if isinstance(ts, datetime):
        ts = ts.timestamp()
    return datetime.fromtimestamp(int(ts), timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def close_ts(d):
    return session_times(d)[2].timestamp()


# ---------------------------------------------------------------- helpers
def num(v, hi=1e7):
    """A positive number below hi (prices by default; pass a larger hi for share counts)."""
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, str):
        v = v.replace(',', '').strip()
        if not v:
            return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if 0 < x < hi else None


def is_date(s):
    return isinstance(s, str) and re.fullmatch(r'\d{4}-\d{2}-\d{2}', s) is not None


def plausible(new, old):
    """Reject garbage: more than a 60% fall or a 150% rise from the stored value."""
    return new is not None and (old is None or 0.4 <= new / old <= 2.5)


# ---------------------------------------------------------------- Yahoo Finance
def yahoo_chart(sym, rng, interval, prepost):
    q = urllib.parse.urlencode({'range': rng, 'interval': interval, 'includePrePost': 'true' if prepost else 'false'})
    err = None
    for host in ('query1.finance.yahoo.com', 'query2.finance.yahoo.com'):
        try:
            j = json.loads(http_get(f'https://{host}/v8/finance/chart/{sym}?{q}'))
            res = ((j.get('chart') or {}).get('result')) or []
            if res and isinstance(res[0], dict):
                return res[0]
            err = 'empty result'
        except Exception as e:  # noqa: BLE001 - any failure means "try the next host"
            err = e
    raise SourceError(f'Yahoo {sym}: {err}')


def yahoo_points(res):
    ts = res.get('timestamp') or []
    quote = (((res.get('indicators') or {}).get('quote')) or [{}])[0] or {}
    out = []
    for t, c in zip(ts, quote.get('close') or []):
        c = num(c)
        if isinstance(t, (int, float)) and c is not None:
            out.append((int(t), c))
    return out


def from_yahoo(now, state, today):
    daily, meta, intra = {}, {}, {}
    for k, sym in SYMS.items():
        res = yahoo_chart(sym, '1mo', '1d', False)
        meta[k] = res.get('meta') or {}
        daily[k] = {datetime.fromtimestamp(t, NY).date().isoformat(): round(c, 2) for t, c in yahoo_points(res)}
        if state in ('pre', 'post'):
            intra[k] = yahoo_points(yahoo_chart(sym, '1d', '1m', True))
    live = {}
    if state == 'live':
        for k in SYMS:
            p, t = num(meta[k].get('regularMarketPrice')), meta[k].get('regularMarketTime')
            if p is not None and isinstance(t, (int, float)):
                live[k] = (int(t), p)
    ext = {}
    if state in ('pre', 'post'):
        pre, op, cl, post = session_times(today)
        start = (pre if state == 'pre' else cl).timestamp()
        for k in SYMS:
            bars = [(t, c) for t, c in intra.get(k, []) if start <= t <= now.timestamp() + 60]
            if bars:
                ext[k] = bars[-1]
    return pick_quote(now, state, today, live, ext, daily), closes_for_history(now, daily)


# ---------------------------------------------------------------- CNBC
def cnbc_time(s):
    if not isinstance(s, str):
        return None
    for fmt in ('%Y-%m-%dT%H:%M:%S.%f%z', '%Y-%m-%dT%H:%M:%S%z'):
        try:
            return int(datetime.strptime(s, fmt).timestamp())
        except ValueError:
            pass
    return None


def from_cnbc(now, state, today):
    url = 'https://quote.cnbc.com/quote-html-webservice/restQuote/symbolType/symbol?' + urllib.parse.urlencode({
        'symbols': 'TSLA|SPCX', 'requestMethod': 'itv', 'noform': '1', 'partnerId': '2',
        'fund': '1', 'exthrs': '1', 'output': 'json', 'events': '1'})
    j = json.loads(http_get(url))
    rows = (((j.get('FormattedQuoteResult') or {}).get('FormattedQuote')) or [])
    got = {}
    for r in rows:
        k = {'TSLA': 'T', 'SPCX': 'S'}.get(str(r.get('symbol') or '').upper())
        if k:
            got[k] = r
    if set(got) != set(SYMS):
        raise SourceError('CNBC: both symbols not returned')
    live, ext, daily = {}, {}, {'T': {}, 'S': {}}
    for k, r in got.items():
        last, t = num(r.get('last')), cnbc_time(r.get('last_time'))
        prev = num(r.get('previous_day_closing'))
        e = r.get('ExtendedMktQuote') or {}
        if state == 'live' and last is not None and t:
            live[k] = (t, last)
        if state in ('pre', 'post') and str(e.get('type') or '').upper().startswith(state.upper()):
            ep, et = num(e.get('last')), cnbc_time(e.get('last_time'))
            if ep is not None and et:
                ext[k] = (et, ep)
        # Closes: the last regular price once its session is over, and the previous close.
        if last is not None and t:
            d = datetime.fromtimestamp(t, NY).date()
            if is_trading_day(d) and now.timestamp() >= close_ts(d) + 20 * 60 and t >= close_ts(d) - 60:
                daily[k][d.isoformat()] = round(last, 2)
                if prev is not None:
                    daily[k][prev_trading_day(d).isoformat()] = round(prev, 2)
            elif prev is not None and is_trading_day(d):
                daily[k][prev_trading_day(d).isoformat()] = round(prev, 2)
    return pick_quote(now, state, today, live, ext, daily), closes_for_history(now, daily)


# ---------------------------------------------------------------- quote rules
def pick_quote(now, state, today, live, ext, daily):
    """Both symbols must carry the same kind of price from about the same time; otherwise use closes."""
    n = now.timestamp()
    if state == 'live' and len(live) == 2:
        (tT, pT), (tS, pS) = live['T'], live['S']
        if n - tT <= 20 * 60 and n - tS <= 20 * 60 and abs(tT - tS) <= 15 * 60:
            return {'kind': 'live', 'asOf': today.isoformat(), 'at': max(tT, tS), 'pT': round(pT, 2), 'pS': round(pS, 2)}
    if state in ('pre', 'post') and len(ext) == 2:
        (tT, pT), (tS, pS) = ext['T'], ext['S']
        if n - tT <= 90 * 60 and n - tS <= 90 * 60 and abs(tT - tS) <= 60 * 60:
            return {'kind': state, 'asOf': today.isoformat(), 'at': max(tT, tS), 'pT': round(pT, 2), 'pS': round(pS, 2)}
    done = last_completed_session(now).isoformat()
    common = sorted(d for d in set(daily.get('T', {})) & set(daily.get('S', {})) if d <= done)
    if not common:
        raise SourceError('no common close')
    d = common[-1]
    return {'kind': 'close', 'asOf': d, 'at': int(close_ts(date.fromisoformat(d))),
            'pT': daily['T'][d], 'pS': daily['S'][d]}


def closes_for_history(now, daily):
    done = last_completed_session(now).isoformat()
    common = sorted(d for d in set(daily.get('T', {})) & set(daily.get('S', {})) if d <= done)
    return [(d, daily['T'][d], daily['S'][d]) for d in common]


def merge_history(rows, new):
    m = {}
    for r in rows:
        if isinstance(r, list) and len(r) == 3 and is_date(r[0]) and num(r[1]) and num(r[2]):
            m[r[0]] = [r[0], float(r[1]), float(r[2])]
    for d, pT, pS in new:
        before = [m[k] for k in sorted(m) if k < d]
        ref = before[-1] if before else None
        if ref and not (plausible(pT, ref[1]) and plausible(pS, ref[2])):
            continue
        cur = m.get(d)
        if cur is None or abs(cur[1] - pT) > 0.05 or abs(cur[2] - pS) > 0.05:
            m[d] = [d, round(pT, 2), round(pS, 2)]
    return [m[k] for k in sorted(m)]


# ---------------------------------------------------------------- SEC share counts
def sec_shares(k, contact):
    url = f'https://data.sec.gov/api/xbrl/companyconcept/CIK{SEC_CIK[k]}/dei/EntityCommonStockSharesOutstanding.json'
    j = json.loads(http_get(url, headers={'User-Agent': contact, 'Accept': 'application/json'}, browser=False))
    facts = [f for f in ((j.get('units') or {}).get('shares') or [])
             if f.get('form') in ('10-K', '10-Q', '10-K/A', '10-Q/A') and num(f.get('val'), 1e13)
             and is_date(f.get('end')) and is_date(f.get('filed'))]
    if not facts:
        return None
    groups = {}
    for f in facts:
        groups.setdefault(f.get('accn'), []).append(f)
    best = max(groups.values(), key=lambda g: (max(x['filed'] for x in g), max(x['end'] for x in g)))
    end = max(x['end'] for x in best)
    vals = sorted({int(x['val']) for x in best if x['end'] == end})
    return {'val': sum(vals), 'asOf': end, 'form': best[0].get('form')}


def update_shares(market, contact, log):
    book = market.get('shares') if isinstance(market.get('shares'), dict) else {}
    changed = False
    for k, field in (('T', 'nT'), ('S', 'nS')):
        cur = book.get(k) if isinstance(book.get(k), dict) else {'asOf': market.get('sharesAsOf') or '', 'form': ''}
        try:
            got = sec_shares(k, contact)
        except Exception as e:  # noqa: BLE001
            log(f'SEC {SYMS[k]}: {e}')
            continue
        if not got or got['asOf'] <= (cur.get('asOf') or ''):
            continue
        old = num(market.get(field), 1e13)
        if old and not (0.7 <= got['val'] / old <= 1.3):
            log(f'SEC {SYMS[k]}: {got["val"]} looks wrong next to {int(old)}; kept')
            continue
        market[field] = got['val']
        book[k] = {'asOf': got['asOf'], 'form': got['form']}
        changed = True
    if changed:
        market['shares'] = book
        dates = [book[k]['asOf'] for k in ('T', 'S') if isinstance(book.get(k), dict) and book[k].get('asOf')]
        market['sharesAsOf'] = min(dates) if dates else market.get('sharesAsOf', '')
        market['sharesNote'] = ', '.join(f'{SYMS[k]} {book[k]["asOf"]} {book[k].get("form") or "보고서"}'
                                         for k in ('T', 'S') if isinstance(book.get(k), dict)) + ' 표지 기준(SEC EDGAR)'
    return changed


# ---------------------------------------------------------------- news
def parse_rss(raw, now):
    out = []
    for it in ET.fromstring(raw).iter('item'):
        title = (it.findtext('title') or '').strip()
        link = (it.findtext('link') or '').strip()
        src = it.find('source')
        source = (src.text or '').strip() if src is not None else ''
        if source and title.endswith(' - ' + source):
            title = title[:-len(' - ' + source)].strip()
        if not title or not link.startswith('https://') or len(link) > 500:
            continue
        try:
            ts = parsedate_to_datetime(it.findtext('pubDate') or '')
        except (TypeError, ValueError):
            continue
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        if ts < now - timedelta(days=14) or ts > now + timedelta(hours=1):
            continue
        if not any(w in title.lower() for w in NEWS_WORDS):
            continue
        out.append({'date': ts.astimezone(SEOUL).date().isoformat(), 'source': source[:40], 'title': title[:120],
                    'summary': '', 'url': link, '_ts': ts.timestamp()})
    return out


def fetch_news(now, log):
    items, failed = [], 0
    for q, lang, take in NEWS_FEEDS:
        url = 'https://news.google.com/rss/search?' + urllib.parse.urlencode(dict({'q': q}, **lang))
        try:
            items += parse_rss(http_get(url), now)[:take]
        except Exception as e:  # noqa: BLE001
            failed += 1
            log(f'news "{q}": {e}')
    if failed == len(NEWS_FEEDS):
        return None
    seen, kept = set(), []
    for it in sorted(items, key=lambda x: x['_ts']):  # oldest first, so a later copy loses to the original
        key = re.sub(r'\W+', '', it['title'].lower())[:40]
        if key and key not in seen:
            seen.add(key)
            kept.append(it)
    kept.sort(key=lambda x: x['_ts'], reverse=True)
    return [{k: v for k, v in it.items() if not k.startswith('_')} for it in kept[:6]]


# ---------------------------------------------------------------- files
def read_json(name, default):
    try:
        with open(os.path.join(DATA_DIR, name), encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def write_text(name, text):
    path = os.path.join(DATA_DIR, name)
    try:
        with open(path, encoding='utf-8') as f:
            if f.read() == text:
                return False
    except OSError:
        pass
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(path + '.tmp', 'w', encoding='utf-8') as f:
        f.write(text)
    os.replace(path + '.tmp', path)
    return True


def market_text(m):
    return json.dumps(m, ensure_ascii=False, indent=2) + '\n'


def history_text(rows):
    return '[\n' + ',\n'.join(json.dumps(r, ensure_ascii=False) for r in rows) + '\n]\n'


def news_text(n):
    return json.dumps(n, ensure_ascii=False, indent=2) + '\n'


PRICE_KEYS = ('asOf', 'pT', 'pS', 'quote')


def run(now=None, log=print):
    now = now or datetime.now(timezone.utc).replace(microsecond=0)
    state, today = market_state(now)
    log(f'{iso(now)} · US market: {state} ({today})')
    market = read_json('market.json', {})
    history = read_json('history.json', [])
    news = read_json('news.json', {'at': '', 'items': []})
    before = json.dumps({k: market.get(k) for k in PRICE_KEYS + ('nT', 'nS', 'sharesAsOf', 'sharesNote', 'shares')}, sort_keys=True)

    quote, closes, src, errors = None, [], '', []
    for name, fn in (('Yahoo Finance', from_yahoo), ('CNBC', from_cnbc)):
        try:
            q, c = fn(now, state, today)
        except Exception as e:  # noqa: BLE001
            errors.append(f'{name}: {e}')
            continue
        if not (plausible(q['pT'], num(market.get('pT'))) and plausible(q['pS'], num(market.get('pS')))):
            errors.append(f'{name}: implausible prices {q["pT"]} / {q["pS"]}')
            continue
        quote, closes, src = q, c, name
        break
    for e in errors:
        log('  ' + e)

    changed = []
    new_hist = merge_history(history, closes)
    if write_text('history.json', history_text(new_hist)):
        changed.append('history')

    if quote and quote['asOf'] >= (market.get('asOf') or ''):
        market.update({'asOf': quote['asOf'], 'pT': quote['pT'], 'pS': quote['pS'],
                       'quote': {'kind': quote['kind'], 'at': iso(quote['at'])}})
    ny = now.astimezone(NY)
    if ny.hour == 7 or os.environ.get('FORCE_SHARES'):
        repo = os.environ.get('GITHUB_REPOSITORY', 'musk-merge')
        contact = f'musk-merge data updater (https://github.com/{repo}) {repo.split("/")[0]}@users.noreply.github.com'
        update_shares(market, contact, lambda s: log('  ' + s))

    after = json.dumps({k: market.get(k) for k in PRICE_KEYS + ('nT', 'nS', 'sharesAsOf', 'sharesNote', 'shares')}, sort_keys=True)
    last = market.get('lastRun') if isinstance(market.get('lastRun'), dict) else {}
    if after != before:
        market['updatedAt'] = iso(now)
    if quote:
        if after != before or last.get('ok') is False:
            market['src'] = src
            market['lastRun'] = {'at': iso(now), 'ok': True, 'note': ''}
    elif last.get('ok', True):  # first failure after a good run: say so once, not every half hour
        market['lastRun'] = {'at': iso(now), 'ok': False, 'note': '시세를 받지 못함'}
    if write_text('market.json', market_text(market)):
        changed.append('market')

    found = fetch_news(now, lambda s: log('  ' + s))
    if found:
        same = [(i['title'], i['url']) for i in found] == [(i.get('title'), i.get('url')) for i in news.get('items') or []]
        if not same and write_text('news.json', news_text({'at': iso(now), 'items': found})):
            changed.append('news')

    if quote:
        log(f'  {quote["kind"]} {quote["asOf"]} TSLA {quote["pT"]} SPCX {quote["pS"]} '
            f'ratio {quote["pT"] / quote["pS"]:.2f} via {src}')
    log('  changed: ' + (', '.join(changed) if changed else 'nothing'))
    return changed


if __name__ == '__main__':
    try:
        run()
    except Exception as e:  # noqa: BLE001 - never fail the job; the page shows the last good data
        print(f'unexpected error: {e!r}', file=sys.stderr)
    sys.exit(0)
