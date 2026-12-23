#!/usr/bin/env python3
"""Seriallar: avtomatik yoxlama.

  python scripts/update.py daily     yeni sezon, tarix və seriyaları yoxlayır, şəkilləri yükləyir, Telegram-a yazır
  python scripts/update.py inbox     Telegram botuna yazılan serial adlarını data/inbox.json faylına yığır
  python scripts/update.py suggest   "Nə baxım?" üçün təklif siyahısını yeniləyir

Skript data/library.json faylına heç vaxt yazmır: ora yalnız panel yazır.
Lazım olan GitHub Secrets: TELEGRAM_TOKEN, TELEGRAM_CHAT (olmasa, mesaj sadəcə göndərilmir).
"""
import colorsys, datetime as dt, gzip, io, json, os, re, sys, time, urllib.error, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / 'data'
API = os.getenv('TVMAZE_API', 'https://api.tvmaze.com')
IMDB = os.getenv('IMDB_RATINGS', 'https://datasets.imdbws.com/title.ratings.tsv.gz')
IMG = 'https://static.tvmaze.com/uploads/images/'
MAPS = json.loads((DATA / 'maps.json').read_text('utf-8'))
TODAY = dt.datetime.now(dt.timezone(dt.timedelta(hours=4))).date()   # Bakı vaxtı
TOKEN, CHAT = os.getenv('TELEGRAM_TOKEN', ''), os.getenv('TELEGRAM_CHAT', '')
TG = os.getenv('TELEGRAM_API', 'https://api.telegram.org')
PANEL = os.getenv('PANEL_URL', '')


def load(name, default):
    p = DATA / name
    return json.loads(p.read_text('utf-8')) if p.exists() else default


def save(name, obj):
    """Hər giriş ayrıca sətirdə: git fərqləri kiçik və oxunaqlı qalır."""
    f = lambda o: json.dumps(o, ensure_ascii=False, separators=(',', ':'))
    if isinstance(obj, dict):
        body = '{\n' + ',\n'.join(f(str(k)) + ':' + f(v) for k, v in obj.items()) + '\n}\n'
    else:
        body = '[\n' + ',\n'.join(f(v) for v in obj) + '\n]\n'
    (DATA / name).write_text(body, 'utf-8')


def fetch(url, tries=6):
    for n in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'seriallar-panel'}), timeout=30) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            time.sleep(4 if e.code == 429 else 2)
        except OSError:
            time.sleep(2 + n)
    raise RuntimeError('Cavab yoxdur: ' + url)


def api(path):
    raw = fetch(API + path)
    return json.loads(raw) if raw else None


def short(url):
    """https://static.tvmaze.com/uploads/images/medium_portrait/137/343264.jpg -> 137/343264.jpg"""
    return '/'.join(url.split('/')[-2:]) if url else ''


def compact(s):
    """TVmaze cavabından panelə lazım olan hissə. app.js-dəki compact() ilə eyni quruluşdur."""
    em = s.get('_embedded', {})
    net = s.get('network') or s.get('webChannel') or {}
    code = (net.get('country') or {}).get('code')
    cast = {}
    for c in em.get('cast', []):
        cast.setdefault(c['person']['name'], short((c['person'].get('image') or {}).get('medium')))
    rt = s.get('averageRuntime') or s.get('runtime') or 45
    return {
        'n': s['name'], 'y': (s.get('premiered') or '')[:4], 'p': net.get('name') or '',
        'g': ', '.join(dict.fromkeys(MAPS['genres'].get(g, g) for g in s.get('genres', []))),
        'c': MAPS['countries'].get(code, (net.get('country') or {}).get('name') or ''),
        'st': s.get('status'), 'r': (s.get('rating') or {}).get('average'), 'rt': rt, 'u': s.get('updated', 0),
        'imdb': (s.get('externals') or {}).get('imdb'),
        'im': short((s.get('image') or {}).get('medium')),
        'se': [[x['number'], x.get('episodeOrder'), x.get('premiereDate')] for x in em.get('seasons', []) if x.get('number')],
        'ep': [[e['season'], e['number'], e['airdate'], e['name']] + ([e['runtime']] if e.get('runtime') and e['runtime'] != rt else [])
               for e in em.get('episodes', []) if e.get('number') and e.get('airdate')],
        'ca': [[k, v] for k, v in list(cast.items())[:30]],
    }


def show(i):
    return api(f'/shows/{i}?embed[]=seasons&embed[]=episodes&embed[]=cast&embed[]=images')


# ---------- şəkillər ----------
def tint(im):
    m = im.convert('RGB').resize((60, 60)).quantize(12).convert('RGB')
    best = (-1, 0, 0)
    for n, (r, g, b) in m.getcolors(3600):
        h, l, s = colorsys.rgb_to_hls(r / 255, g / 255, b / 255)
        score = n ** .5 * s * (1 - abs(2 * l - .9) * .8)
        best = max(best, (score, h, s))
    rgb = colorsys.hls_to_rgb(best[1], .3, min(.62, max(.25, best[2])))
    return '#%02x%02x%02x' % tuple(int(x * 255) for x in rgb)


def picture(url, path, width, quality):
    from PIL import Image
    raw = fetch(url)
    if not raw:
        return None
    im = Image.open(io.BytesIO(raw)).convert('RGB')
    im.thumbnail((width, width * 2))
    path.parent.mkdir(parents=True, exist_ok=True)
    im.save(path, 'WEBP', quality=quality)
    return im


def pictures(i, raw, cat, old):
    """Poster və geniş kadr yalnız bir dəfə yüklənir; poster TVmaze-də dəyişəndə təzələnir."""
    for k in ('q', 'b', 'col'):
        if old.get(k):
            cat[k] = old[k]
    im = None
    if raw.get('image') and (not cat.get('q') or cat['im'] != old.get('im')):
        im = picture(raw['image']['original'], ROOT / f'img/p/{i}.webp', 340, 76)
        if im:
            cat['q'] = old.get('q', 0) + 1
    if not cat.get('b'):
        bg = sorted((x for x in raw['_embedded'].get('images', []) if x['type'] == 'background'), key=lambda x: not x['main'])
        if bg:
            im = picture(bg[0]['resolutions']['original']['url'], ROOT / f'img/b/{i}.webp', 1280, 60) or im
            cat['b'] = 1
    if im and (not cat.get('col') or cat.get('b') != old.get('b')):
        cat['col'] = tint(im)


# ---------- nə dəyişib ----------
def aired(cat, day):
    out = {}
    for e in cat['ep']:
        if e[2] <= day:
            out[e[0]] = out.get(e[0], 0) + 1
    return out


def dates(cat):
    """Sezon -> başlama tarixi (sezonun özündən, olmasa ilk seriyasından)."""
    d = {s[0]: s[2] for s in cat['se'] if s[2]}
    for e in cat['ep']:
        d.setdefault(e[0], e[2])
    return d


def changes(old, new, since, today):
    """[(növ, sezon, tarix, əlavə)] — since tarixindən sonra bu günə qədər olan yeniliklər."""
    out, day = [], today.isoformat()
    last = max(aired(new, day), default=0)
    od, nd = dates(old), dates(new)
    known = {s[0] for s in old['se']} | set(od)
    for n, *_ in new['se']:
        if n > last and n not in known and n not in nd:
            out.append(('conf', n, day, ''))
    for n, d in nd.items():
        if d > day and od.get(n) != d:
            out.append(('date', n, d, ''))
        if (dt.date.fromisoformat(d) - today).days == 1:
            out.append(('soon', n, d, ''))
    order = {s[0]: s[1] for s in new['se']}
    fresh = {}
    for e in new['ep']:
        if since < e[2] <= day:
            fresh.setdefault(e[0], []).append(e)
    for n, eps in fresh.items():
        total = [e for e in new['ep'] if e[0] == n]
        finished = max(e[2] for e in total) <= day and len(total) >= (order.get(n) or 0)
        out.append(('done' if finished else 'ep', n, max(e[2] for e in eps), f'{len(total)}' if finished else ', '.join(str(e[1]) for e in eps)))
    if old['st'] != 'Ended' and new['st'] == 'Ended':
        out.append(('end', 0, day, ''))
    return out


MON = 'yanvar fevral mart aprel may iyun iyul avqust sentyabr oktyabr noyabr dekabr'.split()
nice = lambda d: f'{int(d[8:])} {MON[int(d[5:7]) - 1]} {d[:4]}'
nth = lambda n: f"{n}-{['cu', 'ci', 'ci', 'cü', 'cü', 'ci', 'cı', 'ci', 'ci', 'cu'][n % 10]}"


def sentence(kind, n, d, x):
    return {'conf': f'{nth(n)} sezon təsdiqləndi, tarixi hələ yoxdur',
            'date': f'{nth(n)} sezonun tarixi bəlli oldu: {nice(d)}',
            'soon': f'Sabah {nth(n)} sezon başlayır',
            'ep': f'{nth(n)} sezon, {x} nömrəli seriya çıxdı' if ',' not in x else f'{nth(n)} sezonun yeni seriyaları çıxdı: {x}',
            'done': f'{nth(n)} sezon tam çıxdı, {x} seriya',
            'end': 'Serial bağlandı'}[kind]


# ---------- Telegram ----------
def tg(method, **data):
    req = urllib.request.Request(f'{TG}/bot{TOKEN}/{method}', urllib.parse.urlencode(data).encode())
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.load(r)
    except (urllib.error.URLError, OSError) as e:
        print('Telegram cavab vermədi:', method, getattr(e, 'code', type(e).__name__))   # token log-a düşmür
        return None


def esc(s):
    return str(s).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


def send(title, text, cat, i):
    link = f'\n<a href="{PANEL}#show-{i}">Paneldə aç</a>' if PANEL else ''
    body = f'<b>{esc(title)}</b>\n{esc(text)}{link}'
    ok = cat.get('im') and tg('sendPhoto', chat_id=CHAT, photo=IMG + 'original_untouched/' + cat['im'], caption=body, parse_mode='HTML')
    ok = ok or tg('sendMessage', chat_id=CHAT, text=body, parse_mode='HTML')
    return bool(ok)


def inbox():
    if not TOKEN:
        return print('Telegram qoşulmayıb.')
    box = load('inbox.json', {'last': 0, 'items': []})
    got = tg('getUpdates', offset=box['last'] + 1, timeout=0) or {'result': []}
    new = 0
    for u in got['result']:
        box['last'] = max(box['last'], u['update_id'])
        m = u.get('message') or {}
        text = (m.get('text') or m.get('caption') or '').strip()
        who = str((m.get('chat') or {}).get('id'))
        if not CHAT and who != 'None':      # hələ bağlanmayıb: hərəyə yalnız öz nömrəsini deyir
            tg('sendMessage', chat_id=who, text=f'Sənin nömrən: {who}\nBunu GitHub-da TELEGRAM_CHAT adlı secret kimi yaz.')
            continue
        if who != str(CHAT) or not text:
            continue
        if text.startswith('/'):
            tg('sendMessage', chat_id=CHAT, text='Serialın adını yaz, Baxacağam siyahısına düşsün.')
            continue
        box['items'].append({'i': u['update_id'], 't': text[:500], 'd': TODAY.isoformat()})
        new += 1
    if got['result']:
        box['items'] = box['items'][-200:]
        save('inbox.json', box)
    if new:
        tg('sendMessage', chat_id=CHAT, text=f'{new} qeyd alındı, paneli açanda Baxacağam siyahısında görəcəksən.')
    print('Yeni qeyd:', new)


# ---------- IMDb reytinqi ----------
def imdb_table(want):
    out = {}
    with gzip.open(io.BytesIO(fetch(IMDB) or b''), 'rt', encoding='utf-8') as f:
        for line in f:
            t, r, v = line.split('\t')
            if t in want:
                out[t] = (float(r), int(v))
    return out


def ratings(*groups):
    """IMDb-nin açıq gündəlik faylından reytinq (açarsız). Fayl açılmasa, köhnə reytinq qalır."""
    try:
        for i, c in (x for g in groups for x in g):
            if 'imdb' not in c:
                c['imdb'] = ((api(f'/shows/{i}') or {}).get('externals') or {}).get('imdb')
                time.sleep(.5)
        got = imdb_table({c['imdb'] for g in groups for _, c in g if c['imdb']})
        n = 0
        for _, c in (x for g in groups for x in g):
            if c['imdb'] in got:
                c['ir'] = got[c['imdb']][0]
                n += 1
        print('IMDb reytinqi:', n)
    except (RuntimeError, OSError, EOFError, ValueError) as e:
        print('IMDb reytinqi yenilənmədi:', type(e).__name__)


# ---------- gündəlik yoxlama ----------
def daily():
    lib, cat = load('library.json', {}), load('catalog.json', {})
    state = load('state.json', {})
    items = {k: v for k, v in lib.get('items', {}).items() if not v.get('del')}
    prefs = lib.get('set', {}).get('tg', {})
    since = state.get('day') or (TODAY - dt.timedelta(days=1)).isoformat()
    upd = api('/updates/shows?since=week') or {}
    if (TODAY - dt.date.fromisoformat(since)).days > 6:
        upd = {k: 9e12 for k in items}
    sent, touched = 0, 0
    for i, it in items.items():
        old = cat.get(i)
        new = old
        if not old or upd.get(i, 0) > old['u']:
            raw = show(i)
            if not raw:
                continue
            new = compact(raw)
            pictures(i, raw, new, old or {})
            if (old or {}).get('ir'):
                new['ir'] = old['ir']
            cat[i] = new
            touched += 1
            time.sleep(.5)
        if not old:
            continue
        title = it.get('ru') or it.get('en') or new['n']
        for kind, n, d, x in changes(old, new, since, TODAY):
            if it.get('plan') and kind in ('ep', 'soon'):
                continue
            print(title, '-', sentence(kind, n, d, x))
            if TOKEN and CHAT and prefs.get(kind, kind != 'ep'):
                sent += send(title, sentence(kind, n, d, x), new, i)
    for i in [i for i in cat if i not in items]:
        del cat[i]
        for f in ('p', 'b'):
            (ROOT / f'img/{f}/{i}.webp').unlink(missing_ok=True)
    sug = load('suggest.json', [])
    ratings(cat.items(), [(c['id'], c) for c in sug])
    save('catalog.json', cat)
    save('suggest.json', sug)
    save('state.json', {'day': TODAY.isoformat()})
    print(f'{len(items)} serial, {touched} yeniləndi, {sent} mesaj göndərildi.')


# ---------- təkliflər ----------
def ru_names(shows):
    """Rusca ad və rusca Vikipediya məqaləsi (Wikidata, açarsız)."""
    by = {c['imdb']: c for c in shows if c.get('imdb')}
    ids = list(by)
    for n in range(0, len(ids), 60):
        q = ('SELECT ?m ?l ?t WHERE{VALUES ?m{' + ' '.join(f'"{x}"' for x in ids[n:n + 60]) + '} ?i wdt:P345 ?m. '
             'OPTIONAL{?i rdfs:label ?l FILTER(lang(?l)="ru")} '
             'OPTIONAL{?a schema:about ?i;schema:isPartOf <https://ru.wikipedia.org/>;schema:name ?t}}')
        try:
            raw = fetch('https://query.wikidata.org/sparql?format=json&query=' + urllib.parse.quote(q), 3)
            for b in json.loads(raw)['results']['bindings']:
                c = by[b['m']['value']]
                name = (b.get('l') or b.get('t') or {}).get('value', '')
                c['ru'] = re.sub(r'\s*\((теле|мини-)?сериал.*\)$', '', name, flags=re.I)
                c['rw'] = b.get('t', {}).get('value', '')
        except (RuntimeError, ValueError, TypeError) as e:
            print('Rusca adlar alınmadı:', type(e).__name__)


# Netflix kimi platformaların ölkəsi boş gəlir: dil birmənalıdırsa, ölkə ondan götürülür
LANG = {'Korean': 'Южная Корея', 'Japanese': 'Япония', 'Turkish': 'Турция', 'German': 'Германия', 'French': 'Франция', 'Norwegian': 'Норвегия',
        'Swedish': 'Швеция', 'Danish': 'Дания', 'Italian': 'Италия', 'Polish': 'Польша', 'Hindi': 'Индия', 'Hebrew': 'Израиль', 'Russian': 'Россия'}


def tidy(c, raw):
    c['c'] = c['c'] or LANG.get(raw.get('language'), '')
    c['g'] = ', '.join(g for g in c['g'].split(', ') if g in MAPS['genres'].values())


def suggest(keep=70, per=14):
    from collections import Counter
    lib, cat = load('library.json', {}), load('catalog.json', {})
    mine = set(lib.get('items', {}))
    liked = Counter(g for i, c in cat.items() for g in (lib['items'].get(i, {}).get('g') or c['g']).split(', '))
    top = max(liked.values(), default=1)
    pool, wide, page, empty = [], [], 0, 0
    with ThreadPoolExecutor(4) as ex:
        while empty == 0:
            t = time.time()
            for chunk in ex.map(lambda p: api(f'/shows?page={p}'), range(page, page + 18)):
                if chunk is None:
                    empty += 1
                    continue
                for s in chunk:
                    r = (s.get('rating') or {}).get('average') or 0
                    if (s['type'] in ('Scripted', 'Animation') and r >= 7.6 and s.get('weight', 0) >= 93 and s.get('image')
                            and (s.get('premiered') or '')[:4] >= '2008' and str(s['id']) not in mine and 'Children' not in s['genres']):
                        g = {MAPS['genres'].get(x, x) for x in s['genres']}
                        fit = sum(liked[x] for x in g) / top / max(len(g), 1)
                        pool.append((fit * 3 + r + s['weight'] / 50 + (0 if s['type'] == 'Scripted' else -1.5), s['id']))
                    if (s['type'] in ('Scripted', 'Animation') and s.get('weight', 0) >= 80 and s.get('image') and (s.get('externals') or {}).get('imdb')
                            and (s.get('premiered') or '')[:4] >= '1998' and str(s['id']) not in mine and 'Children' not in s['genres']):
                        net = s.get('network') or s.get('webChannel') or {}
                        wide.append((s['externals']['imdb'], s['id'], [MAPS['genres'][x] for x in s['genres'] if x in MAPS['genres']], (net.get('country') or {}).get('code')))
            page += 18
            time.sleep(max(0, 9.5 - (time.time() - t)))
    pool.sort(reverse=True)
    ids = [i for _, i in pool[:keep]]
    # hər janr və ölkə üzrə IMDb-də ən yaxşılar: «top 5 qorxu», «Koreya serialı tap» kimi istəklər üçün
    try:
        top = imdb_table({w[0] for w in wide})
        best = sorted((w for w in wide if top.get(w[0], (0, 0))[1] >= 8000), key=lambda w: -top[w[0]][0])
        cnt = Counter()
        for _, i, g, c in best:
            keys = {('g', x) for x in g} | {('c', c)}
            if any(cnt[k] < (per if k[0] == 'g' else 8) for k in keys if k[1]):
                cnt.update(keys)
                ids.append(i)
    except (RuntimeError, OSError, EOFError, ValueError) as e:
        print('IMDb siyahısı alınmadı:', type(e).__name__)
    out = []
    for i in dict.fromkeys(ids):
        raw = show(i)
        time.sleep(.5)
        if not raw:
            continue
        if 'Adult' in raw['genres']:
            continue
        c = compact(raw)
        tidy(c, raw)
        bg = sorted((x for x in raw['_embedded'].get('images', []) if x['type'] == 'background'), key=lambda x: not x['main'])
        n = {}
        for e in c.pop('ep'):
            if e[2] <= TODAY.isoformat():
                n[e[0]] = n.get(e[0], 0) + 1
        c.pop('se')
        c.update(id=i, a=[[k, v] for k, v in n.items()], ca=[x[0] for x in c['ca'][:15]], bg=short(bg[0]['resolutions']['original']['url']) if bg else '')
        if n:
            out.append(c)
    ratings([(c['id'], c) for c in out])
    ru_names(out)
    save('suggest.json', out)
    print(len(pool), 'namizəd,', len(out), 'təklif saxlanıldı.')


if __name__ == '__main__':
    {'daily': daily, 'inbox': inbox, 'suggest': suggest}[sys.argv[1] if len(sys.argv) > 1 else 'daily']()
