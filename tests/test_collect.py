"""실제 공사 서버 대신 모의 서버로 확인한다: python -m unittest discover tests"""
import json, os, sys, tempfile, threading, unittest, io, contextlib
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from xml.sax.saxutils import escape
sys.path.insert(0, str(Path(__file__).parent.parent))
os.environ.update(GARAK_WAIT='0', GARAK_TEST='1')
import collect

NAMES = ['대파(일반)|1키로단', '양파|15키로', '사과 부사|10키로상자', '무순|.5키로', '다발무|1000키로'] + [f'나물{i}|4키로상자' for i in range(110)]
MODE = {}


def rows(day):
    n = int(day)
    if MODE.get('holiday') == day: return []
    if MODE.get('same') == day: n -= 1
    r = [(k.split('|')[0], '1', g, '10', k.split('|')[1], str(1000 + n % 100 * 10 - j * 5), '900', '0', '99', '0', g, 'x', '0', '1')
         for k in NAMES for j, g in enumerate('특상중하')]
    return r[:40] if MODE.get('partial') == day else r


class H(BaseHTTPRequestHandler):
    def do_GET(self):
        q = {k: v[0] for k, v in parse_qs(urlsplit(self.path).query, keep_blank_values=True).items()}
        MODE.setdefault('prev', {})[q['p_ymd']] = q['p_jymd']
        if MODE.get('down') == q['p_ymd']:
            return self.send_error(500)
        MODE['calls'] = MODE.get('calls', 0) + 1
        size = min(int(q['pagesize']), MODE.get('cap', 10))
        i = (int(q['pageidx']) - 1) * int(q['pagesize'])  # 줄 수 제한이 있어도 건너뛰는 폭은 요청값을 따르는 까다로운 경우
        page = rows(q['p_ymd'])[i:i + size]
        if MODE.get('html'): b = '<html><body>승인되지 않은 요청<br></body></html>'
        elif MODE.get('json'): b = json.dumps({'resultData': [{f'F{n}': v for n, v in enumerate(r)} for r in page]})
        else: b = '<lists>' + ''.join('<list>' + ''.join(f'<F{n}>{escape(v)}</F{n}>' for n, v in enumerate(r)) + '</list>' for r in page) + '</lists>'
        self.send_response(200); self.end_headers(); self.wfile.write(b.encode())

    def log_message(self, *a): pass


class T(unittest.TestCase):
    @classmethod
    def setUpClass(c):
        c.s = HTTPServer(('127.0.0.1', 0), H); threading.Thread(target=c.s.serve_forever, daemon=True).start()
        os.environ['GARAK_API_URL'] = f'http://127.0.0.1:{c.s.server_port}/x.do?id=9&passwd=SECRET&dataid=d&p_ymd=20200101'

    @classmethod
    def tearDownClass(c): c.s.shutdown(); c.s.server_close()

    def setUp(self):
        MODE.clear(); t = Path(tempfile.mkdtemp()); (t / 'docs').mkdir()
        collect.DAYS, collect.OUT = t / 'data', t / 'docs' / 'prices.json'

    def run_at(self, d, h=9):
        o = io.StringIO()
        with contextlib.redirect_stdout(o):
            collect.main(datetime(2026, 12, d, h, tzinfo=collect.KST))
        self.assertNotIn('SECRET', o.getvalue())
        return o.getvalue()

    def out(self): return json.loads(collect.OUT.read_text('utf-8'))

    def test_first_run(self):
        self.run_at(24); j = self.out()
        self.assertEqual(j['days'], ['202612' + x for x in '17 18 19 21 22 23 24'.split()])
        by = {i['n']: i for i in j['items']}
        self.assertEqual(by['대파']['g'], [1240, 1235, 1230, 1225]); self.assertEqual(by['대파']['h'][-2:], [1225, 1235])
        self.assertEqual(by['무순']['u'], '0.5키로'); self.assertNotIn('사과 부사', by); self.assertNotIn('다발무', by)
        self.assertEqual(MODE['prev']['20261221'], '20261219')

    def test_big_page_is_fast_and_same(self):
        self.run_at(24); slow, n = self.out()['items'], MODE['calls']
        self.setUp(); MODE['cap'] = 5000; self.run_at(24)
        self.assertEqual(self.out()['items'], slow); self.assertLess(MODE['calls'], n / 5)

    def test_time_limit_keeps_received_days(self):
        self.run_at(23); old = collect.LIMIT
        try:
            collect.LIMIT = -1
            with self.assertRaises(collect.Stop): self.run_at(24)
        finally: collect.LIMIT = old
        self.assertEqual(self.out()['days'][-1], '20261223')

    def test_json(self): MODE['json'] = 1; self.run_at(24); self.assertEqual(self.out()['days'][-1], '20261224')

    def test_holiday_same_partial(self):
        for m in ('holiday', 'same', 'partial'):
            with self.subTest(m):
                self.setUp(); MODE[m] = '20261224'; self.run_at(24); self.assertEqual(self.out()['days'][-1], '20261223')
                MODE.clear(); self.run_at(24, 12); self.assertEqual(self.out()['days'][-1], '20261224')

    def test_failure_keeps_last(self):
        self.run_at(23); MODE['down'] = '20261224'
        with self.assertRaises(collect.Stop) as e: self.run_at(24)
        self.assertNotIn('SECRET', str(e.exception)); self.assertEqual(self.out()['days'][-1], '20261223')

    def test_not_approved(self):
        MODE['html'] = 1
        with self.assertRaises(collect.Stop): self.run_at(24)

    def test_wrong_address(self):
        old = os.environ['GARAK_API_URL']
        try:
            for u in ('https://garak.co.kr.evil.com/a?id=1&passwd=2', 'https://www.garak.co.kr/a?id=1', '3275'):
                os.environ['GARAK_API_URL'] = u
                with self.assertRaises(collect.Stop): collect.load_url()
        finally: os.environ['GARAK_API_URL'] = old


if __name__ == '__main__':
    unittest.main()
