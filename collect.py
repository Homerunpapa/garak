"""가락시장 일일 시세 자동 수집 (파이썬 기본 기능만 사용)

GARAK_API_URL 환경변수에 승인 후 받은 호출 주소 전체를 넣으면
날짜와 페이지 번호만 바꿔 가며 받아 옵니다.
  python collect.py          오늘 시세 수집 (처음에는 최근 7거래일까지)
  python collect.py --check  12/24 가격을 받아 기존에 확인한 값과 비교
실행 기록은 누구나 볼 수 있으므로 호출 주소와 인증번호는 절대 출력하지 않습니다.
"""
import json, os, re, sys, time
import urllib.error, urllib.parse, urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).parent
DAYS, OUT = ROOT / 'data', ROOT / 'docs' / 'prices.json'
KST = timezone(timedelta(hours=9))
SHOW, KEEP, MAX_PAGES, MIN_ITEMS = 7, 60, 600, 50
GRADES = '특상중하'
UNIT = re.compile(r'^\d*\.?\d+\s*(키로|그람|개|속|단|kg|g)', re.I)
WAIT = float(os.environ.get('GARAK_WAIT', '0.3'))
BIG = 2000              # 한 번에 받아 볼 줄 수
LIMIT = 40 * 60         # 이 시간(초)을 넘기면 받은 날까지만 반영하고 다음 실행에서 이어받는다
START = time.monotonic()

FRUIT = re.compile(r'수박|참외|딸기|멜론|사과|^배( |$)|복숭아|포도|감귤|만감|단감|^감( |$)|자두|대추$|살구|키위|매실|무화과|오디|블루베리|바나나|오렌지$|오렌지 (?!파프)|레몬|체리|망고|파인애플|자몽|석류|앵두|유자')
CATS = [
    ('버섯', r'버섯|양송이|표고|느타리|새송이|팽이'),
    ('쌈·잎채소', r'상추|깻잎|부추|로메인|치커리|케일|비타민|적근대|청경채|시금치'),
    ('고추·피망', r'고추|피망|파프리카|청초'),
    ('파·양파·마늘', r'대파|쪽파|실파|양파|마늘|생강'),
    ('오이·호박·열매', r'오이|호박(?! 고구마)|가지|토마토'),
    ('배추·무·뿌리', r'배추|양배추|^무$|열무|다발무|당근|감자|고구마$|고구마 |연근|비트|콜라비|우엉|토란|(^| )마$'),
]
ETC = '나물·향채·기타'
ORDER = ['파·양파·마늘', '고추·피망', '배추·무·뿌리', '쌈·잎채소', '오이·호박·열매', '버섯', ETC]


class Stop(Exception):
    """사용자에게 보여 줄 수 있는 안전한 오류 문구"""


def category(name):
    if FRUIT.search(name) and '토마토' not in name:
        return None
    if '호박' in name and '고구마' in name or '호박밤' in name:
        return '배추·무·뿌리'
    return next((c for c, p in CATS if re.search(p, name)), ETC)


def load_url():
    raw = os.environ.get('GARAK_API_URL', '').strip().replace('&amp;', '&')
    if not raw:
        return None
    p = urllib.parse.urlsplit(raw)
    host = p.hostname or ''
    local = host == '127.0.0.1' and os.environ.get('GARAK_TEST')
    if not local and not (p.scheme in ('http', 'https') and (host == 'garak.co.kr' or host.endswith('.garak.co.kr'))):
        raise Stop('GARAK_API_URL이 garak.co.kr 주소가 아닙니다. 승인 화면의 호출 주소 전체를 넣어 주세요.')
    q = dict(urllib.parse.parse_qsl(p.query, keep_blank_values=True))
    if not q.get('id') or not q.get('passwd'):
        raise Stop('호출 주소에 id 또는 passwd 값이 없습니다. 주소를 끝까지 복사했는지 확인해 주세요.')
    return p, q


def get(url):
    req = urllib.request.Request(url, headers={'User-Agent': 'garak-price-app/1.0'})
    why = ''
    for n in range(3):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            why = f'응답 코드 {e.code}'
        except Exception as e:
            why = type(e).__name__
        time.sleep(WAIT * 5 * (n + 1))
    raise Stop(f'공사 서버에 연결하지 못했습니다 ({why}).') from None


def records(body):
    """XML 또는 JSON 응답을 [(항목이름, 값), ...] 묶음의 목록으로 바꾼다"""
    text = body.lstrip(b'\xef\xbb\xbf \r\n\t')
    out = []
    if text[:1] in (b'{', b'['):
        def walk(o):
            if isinstance(o, dict):
                flat = [(k, '' if v is None else str(v).strip()) for k, v in o.items() if not isinstance(v, (dict, list))]
                if len(flat) >= 6:
                    out.append(flat)
                for v in o.values():
                    walk(v)
            elif isinstance(o, list):
                for v in o:
                    walk(v)
        walk(json.loads(text.decode('utf-8', 'replace')))
        return out
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        raise Stop('응답이 XML이나 JSON 형식이 아닙니다. 승인 상태와 호출 주소를 확인해 주세요.') from None
    for el in root.iter():
        kids = list(el)
        if len(kids) >= 6 and all(len(k) == 0 for k in kids):
            out.append([(k.tag, (k.text or '').strip()) for k in kids])
    return out


def number(s):
    s = s.replace(',', '')
    return float(s) if re.fullmatch(r'\d+(\.\d+)?', s) else None


def read_row(rec):
    """공사 안내 표의 순서(품목명, 품목코드, 등급, 거래수량, 거래단위수량, 평균가격, 전일평균가격)로 읽는다"""
    v = [x for _, x in rec]
    for i in range(2, len(v) - 3):
        if v[i] in GRADES and len(v[i]) == 1 and UNIT.match(v[i + 2]):
            price = number(v[i + 3])
            name = v[i - 2]
            if name and not number(name) and price is not None:
                return name, re.sub(r'\s', '', v[i + 2]), v[i], round(price)
    return None


def fetch_day(url, day, prev):
    p, given = url
    d = datetime.strptime(day, '%Y%m%d')
    base = {'pagesize': '10', 'd_cd': '2', 'p_pos_gubun': '1', **given,
            'p_ymd': day, 'p_jymd': prev, 'p_jjymd': (d - timedelta(days=365)).strftime('%Y%m%d'), 'pum_nm': ''}

    def page(size, idx):
        if time.monotonic() - START > LIMIT:
            raise Stop('시간이 오래 걸려 여기까지만 반영합니다. 다음 실행에서 이어받습니다.')
        q = urllib.parse.urlencode({**base, 'pagesize': size, 'pageidx': str(idx)})
        recs = records(get(urllib.parse.urlunsplit((p.scheme, p.netloc, p.path, q, ''))))
        rows = [read_row(x) for x in recs]
        if len(recs) > 1 and not any(rows):
            raise Stop('응답 항목 순서가 안내와 다릅니다. 항목 이름: ' + ', '.join(k for k, _ in recs[0]))
        return [x for x in rows if x]

    # 하루치를 한 번에 받아 보고, 서버가 줄 수를 제한하면 원래 크기로 나눠 받는다
    size = str(BIG)
    try:
        first = page(size, 1)
    except Stop:
        if time.monotonic() - START > LIMIT:
            raise
        first = []
    if len(first) < 400:
        size = base['pagesize']
        first = page(size, 1)
    items, seen, rows = {}, set(), first
    for idx in range(2, MAX_PAGES + 2):
        fresh = False
        for name, unit, grade, price in rows:
            if (name, unit, grade) in seen:
                continue
            seen.add((name, unit, grade))
            fresh = True
            if price > 0:
                items.setdefault(f'{name}|{unit}', {})[grade] = price
        if not fresh:
            return items
        time.sleep(WAIT)
        rows = page(size, idx)
    raise Stop('페이지가 너무 많아 중단했습니다.')


def saved():
    return sorted(f.stem for f in DAYS.glob('2*.json'))


def read(day):
    return json.loads((DAYS / f'{day}.json').read_text('utf-8'))


def save_day(day, items):
    """믿을 수 있는 하루치만 저장한다. 저장했으면 True"""
    if len(items) < MIN_ITEMS:
        print(f'{day}: 자료 없음 (휴장일이거나 아직 올라오지 않음)')
        return False
    before = [d for d in saved() if d < day]
    if before:
        old = read(before[-1])
        if items == old:
            print(f'{day}: 직전 거래일과 모든 가격이 같아 새 자료로 보지 않음')
            return False
        if len(items) < len(old) * 0.5:
            print(f'{day}: 품목이 절반 이하라 아직 집계 중인 것으로 보고 저장하지 않음')
            return False
    DAYS.mkdir(exist_ok=True)
    (DAYS / f'{day}.json').write_text(json.dumps(items, ensure_ascii=False, separators=(',', ':')), 'utf-8')
    print(f'{day}: {len(items)}개 품목·단위 저장')
    return True


def build(now):
    days = saved()[-SHOW:]
    if not days:
        return
    data = [read(d) for d in days]
    items = []
    for key, g in data[-1].items():
        name, unit = key.split('|')
        cat = category(name)
        kg = re.match(r'(\d+)키로', unit)
        if not cat or '상' not in g or (kg and int(kg[1]) >= 1000):
            continue
        items.append({'n': name.replace('(일반)', '').strip(), 'u': re.sub(r'^\.', '0.', unit), 'c': cat,
                      'g': [g.get(x) for x in GRADES], 'h': [d.get(key, {}).get('상') for d in data]})
    items.sort(key=lambda i: ORDER.index(i['c']))
    OUT.write_text(json.dumps({'updated': now.isoformat(timespec='minutes'), 'days': days, 'items': items},
                              ensure_ascii=False, separators=(',', ':')), 'utf-8')
    print(f'화면용 자료 완성: {days[-1]} 기준 {len(items)}개')


CHECK = {'대파(일반)|1키로단': 1597, '양파|15키로': 21889, '청양고추|10키로상자': 134784, '무|20키로상자': 8920,
         '깻잎|100속': 52227, '배추|10키로망대': 4867, '부추(일반)|500그람단': 5947, '깐마늘 대서|20키로': 178844}


def check(url):
    got = fetch_day(url, '20261224', '20261223')
    ok = 0
    for k, want in CHECK.items():
        have = got.get(k, {}).get('상')
        ok += have == want
        print('일치' if have == want else '다름', k, '기존', want, '/ 받은 값', have)
    print(f'{len(CHECK)}개 중 {ok}개 일치 (전체 {len(got)}개 품목·단위 수신)')
    if ok < 6:
        raise Stop('확인된 가격과 다릅니다. 이 결과를 보내 주시면 원인을 찾을 수 있습니다.')


def main(now=None):
    now = now or datetime.now(KST)
    url = load_url()
    if not url:
        print('GARAK_API_URL이 아직 없어 수집을 건너뜁니다. 화면에는 12/24 자료가 표시됩니다.')
        return
    if '--check' in sys.argv:
        return check(url)
    have = saved()
    first = have[-1] if have else (now - timedelta(days=11)).strftime('%Y%m%d')
    start = max(datetime.strptime(first, '%Y%m%d'), datetime(now.year, now.month, now.day) - timedelta(days=14))
    try:
        day = start
        while day.date() <= now.date():
            if day.weekday() != 6:
                s = day.strftime('%Y%m%d')
                past = [d for d in saved() if d < s]
                prev = past[-1] if past else (day - timedelta(days=2 if day.weekday() == 0 else 1)).strftime('%Y%m%d')
                save_day(s, fetch_day(url, s, prev))
            day += timedelta(days=1)
    finally:  # 중간에 끊겨도 받은 날까지는 화면에 반영한다
        for d in saved()[:-KEEP]:
            (DAYS / f'{d}.json').unlink()
        build(now)


if __name__ == '__main__':
    sys.stdout.reconfigure(line_buffering=True)  # 진행 상황을 바로 보여 준다
    try:
        main()
    except Stop as e:
        print('오류:', e)
        sys.exit(1)
    except Exception as e:  # 주소가 섞여 나올 수 있어 종류만 알린다
        print('오류: 예상하지 못한 문제', type(e).__name__)
        sys.exit(1)
