"""차트 패턴(트레이딩뷰 '차트 패턴' 6종) 자동 탐지 + 엘리엇 파동과 비교 — 파이썬 전용(빌드), 화면은 표시만(사용자 12/5).

패턴: ABCD · XABCD 하모닉(가틀리·뱃·버터플라이·크랩) · 사이퍼 · 쓰리 드라이브 · 헤드 앤 숄더(역 포함) · 삼각형(수렴).
꼭지점 = 일봉 종가 지그재그(엘리엇 일봉 뼈대 CLOSE_SKEL 과 같음), 문턱 = 엘리엇 일봉 문턱(auto_th 1.5배·2~8%)과 그 2배 두 단계.
신호 날 = 미래를 보지 않고 패턴을 알 수 있는 첫날: 하모닉·ABCD·쓰리 드라이브 = 마지막 꼭지(D)에서 문턱만큼 되돌아 꼭지가 확정된 날,
헤드 앤 숄더 = 목선 종가 이탈, 삼각형 = 변 종가 이탈. → 일일 검증(앞·뒤 절반)에 들어가 패턴별 유효·약함·역효과가 매일 판정됨.
엘리엇 비교: 패턴 핵심 꼭지(D·머리 뒤 오른어깨·E) ±3거래일 안에 끝난 엘리엇 파동(인터미디에이트·마이너)이 있는지와 그 라벨 →
일치(반전 자리: 저점 = 2·4·C·E, 고점 = 5·B) / 부분(1·3·A 등 = 한 파동 되돌림 자리) / 불일치(엘리엇은 그 꼭지를 지나는 한 파동).
지금 상태 비교: 최근 20거래일 패턴 방향 ↔ 엘리엇 진행 중 인터미디에이트 방향(같음 = 일치, 다름 = 충돌)."""
import math

# 비율 허용 범위(트레이딩뷰·하모닉 통상값, 넓게)
HARM = {   # 이름: (AB/XA, BC/AB, CD/BC, AD/XA)
    '가틀리': ((.55, .68), (.382, .886), (1.13, 1.618), (.75, .82)),
    '뱃': ((.35, .52), (.382, .886), (1.618, 2.618), (.85, .92)),
    '버터플라이': ((.75, .82), (.382, .886), (1.618, 2.618), (1.27, 1.618)),
    '크랩': ((.382, .618), (.382, .886), (2.24, 3.618), (1.55, 1.70)),
}
ABCD_R = ((.382, .886), (1.13, 2.618), (.75, 1.33))        # BC/AB, CD/BC, CD/AB(AB = CD)
CYPHER = ((.382, .618), (1.13, 1.414), (.75, .82))          # AB/XA, XC/XA, CD/XC(D = XC 의 78.6% 되돌림)
DRIVE = ((.5, .886), (1.13, 2.0))                          # 되돌림/앞 드라이브, 다음 드라이브/되돌림
SH_TOL = .5                                                # 헤드 앤 숄더: 두 어깨 높이 차 ≤ 머리 높이의 50%
NAMES = ['ABCD', '가틀리', '뱃', '버터플라이', '크랩', '사이퍼', '쓰리드라이브', '헤드앤숄더', '삼각형']
LOW_OK, HIGH_OK = set('24CE'), set('5B')                   # 엘리엇: 저점 반전 자리·고점 반전 자리


def zz(C, th):
    """종가 지그재그 [(봉, 'H'|'L', 값, 확정 봉)] — 확정 봉 = 꼭지에서 문턱만큼 되돌아 꼭지를 알게 된 날(그 전엔 모름)"""
    n = len(C)
    P, dn, ei = [], 0, 0
    for i in range(1, n):
        if dn >= 0:
            if C[i] >= C[ei]:
                dn = dn or 1
                ei = i
            elif C[i] <= C[ei] * (1 - th):
                P.append((ei, 'H', C[ei], i)); dn = -1; ei = i
        else:
            if C[i] <= C[ei]:
                ei = i
            elif C[i] >= C[ei] * (1 + th):
                P.append((ei, 'L', C[ei], i)); dn = 1; ei = i
    return P


def _in(x, r):
    return r[0] <= x <= r[1]


def _r(a, b, c):                                           # |b-c| / |a-b| (로그 가격)
    d = abs(b - a)
    return abs(c - b) / d if d else 0.0


def find(bars, th):
    """[{k: 패턴, up: 상승 반전(1)/하락(0), pts: [(봉, 값)], i: 신호 봉, ...}]"""
    C = [b['close'] for b in bars]
    L = [math.log(c) for c in C]
    P = zz(C, th)
    n = len(C)
    out = []
    for e in range(len(P)):
        q = P[max(0, e - 5):e + 1]
        up = P[e][1] == 'L'                                 # 마지막 꼭지가 저점 = 상승 반전 패턴
        v = [L[x[0]] for x in q]
        cf = P[e][3]
        if len(q) >= 4:                                     # ABCD: A·B·C·D
            A, B, C_, D = v[-4:]
            ab, bc, cd = abs(B - A), abs(C_ - B), abs(D - C_)
            if ab and bc and _in(bc / ab, ABCD_R[0]) and _in(cd / bc, ABCD_R[1]) and _in(cd / ab, ABCD_R[2]) and (D < B if up else D > B):
                out.append({'k': 'ABCD', 'up': int(up), 'pts': [(x[0], x[2]) for x in q[-4:]], 'i': cf})
        if len(q) >= 5:                                     # XABCD 하모닉·사이퍼
            X, A, B, C_, D = v[-5:]
            xa, ab, bc, cd = abs(A - X), abs(B - A), abs(C_ - B), abs(D - C_)
            if xa and ab and bc:
                for nm, (r1, r2, r3, r4) in HARM.items():
                    if _in(ab / xa, r1) and _in(bc / ab, r2) and _in(cd / bc, r3) and _in(abs(D - A) / xa, r4):
                        out.append({'k': nm, 'up': int(up), 'pts': [(x[0], x[2]) for x in q[-5:]], 'i': cf})
                        break
                xc = abs(C_ - X)
                if (C_ > A) == up and _in(ab / xa, CYPHER[0]) and _in(xc / xa, CYPHER[1]) and xc and _in(cd / xc, CYPHER[2]):
                    out.append({'k': '사이퍼', 'up': int(up), 'pts': [(x[0], x[2]) for x in q[-5:]], 'i': cf})
        if len(q) >= 6:                                     # 쓰리 드라이브: 시작·D1·R1·D2·R2·D3(같은 방향 세 번)
            S, D1, R1, D2, R2, D3 = v[-6:]
            sg = -1 if up else 1
            if sg * (D2 - D1) > 0 and sg * (D3 - D2) > 0:
                d1, r1, d2, r2, d3 = abs(D1 - S), abs(R1 - D1), abs(D2 - R1), abs(R2 - D2), abs(D3 - R2)
                if d1 and r1 and r2 and _in(r1 / d1, DRIVE[0]) and _in(r2 / d2, DRIVE[0]) and _in(d2 / r1, DRIVE[1]) and _in(d3 / r2, DRIVE[1]):
                    out.append({'k': '쓰리드라이브', 'up': int(up), 'pts': [(x[0], x[2]) for x in q[-6:]], 'i': cf})
        if len(q) >= 6:                                     # 헤드 앤 숄더(마지막 꼭지 = 오른어깨): 시작·왼어깨·목1·머리·목2·오른어깨
            sg = -1 if up else 1                            # 천장형(하락 반전) = 오른어깨가 고점, 바닥형(역) = 가격을 뒤집어 같은 규칙
            S, LS, N1, H, N2, RS = [sg * x for x in v[-6:]]
            nk = max(N1, N2)
            hh = H - nk
            if H > LS and H > RS and LS > nk and RS > nk and S < min(N1, N2) and hh > 0 and abs(LS - RS) <= SH_TOL * hh:
                i1, i2 = q[-4][0], q[-2][0]
                sl = (L[i2] - L[i1]) / ((i2 - i1) or 1)
                lim = min(n, q[-1][0] + 2 * (q[-1][0] - q[-3][0]) + 1)
                for j in range(q[-1][0] + 1, lim):          # 목선 종가 이탈 = 신호(오른어깨를 넘으면 무효)
                    neck = L[i1] + sl * (j - i1)
                    if sg * L[j] > RS:
                        break
                    if sg * (neck - L[j]) > 0:
                        out.append({'k': '헤드앤숄더', 'up': int(up), 'pts': [(x[0], x[2]) for x in q[-6:]], 'i': j,
                                    'neck': [(i1, C[i1]), (i2, C[i2])], 'tgt': math.exp(neck - sg * hh)})
                        break
        if len(q) >= 5:                                     # 삼각형(수렴): A~E 다섯 꼭지, 고점은 낮아지고 저점은 높아짐 → 변 종가 이탈
            pa = q[-5:]
            hi = [x for x in pa if x[1] == 'H']
            lo = [x for x in pa if x[1] == 'L']
            if len(hi) >= 2 and len(lo) >= 2 and all(hi[k][2] > hi[k + 1][2] for k in range(len(hi) - 1)) \
                    and all(lo[k][2] < lo[k + 1][2] for k in range(len(lo) - 1)):
                (ha, hb), (la, lb) = (hi[-2], hi[-1]), (lo[-2], lo[-1])
                su = (math.log(hb[2]) - math.log(ha[2])) / ((hb[0] - ha[0]) or 1)
                sd = (math.log(lb[2]) - math.log(la[2])) / ((lb[0] - la[0]) or 1)
                w = (pa[-1][0] - pa[0][0])
                for j in range(pa[-1][0] + 1, min(n, pa[-1][0] + w + 1)):
                    top = math.log(hb[2]) + su * (j - hb[0])
                    bot = math.log(lb[2]) + sd * (j - lb[0])
                    if top <= bot:
                        break
                    if L[j] > top or L[j] < bot:
                        out.append({'k': '삼각형', 'up': int(L[j] > top), 'pts': [(x[0], x[2]) for x in pa], 'i': j,
                                    'lines': [[(ha[0], ha[2]), (j, math.exp(top))], [(la[0], la[2]), (j, math.exp(bot))]]})
                        break
    return out


def detect(bars, th):
    """두 단계 문턱(작은 꼭지·큰 꼭지)으로 찾아 신호 봉 기준으로 합침(같은 패턴·같은 날은 큰 단계 우선)."""
    res = {}
    for s, t in ((1, th), (2, th * 2)):
        for p in find(bars, t):
            p['s'] = s
            res[(p['k'], p['i'], p['up'])] = p
    return sorted(res.values(), key=lambda p: (p['i'], p['k']))


def sig_key(p):
    return p['k'] + ('↑' if p['up'] else '↓')


BEAR = {k + '↓' for k in NAMES}


def _ends(ew, tix):
    """엘리엇 끝난 파동 끝 [(봉, 라벨, 고점끝, 등급)] — 인터미디에이트·마이너"""
    out = []
    for g, rows in (ew or {}).get('lv', []):
        if g not in ('인터미디에이트', '마이너'):
            continue
        for r in rows:
            if r[2] or r[0] not in tix:
                continue
            lab = r[1].replace('(', '').replace(')', '')
            out.append((tix[r[0]], lab, r[4], g, r[1]))
    return out


def ew_match(p, ends, key_i):
    """패턴 핵심 꼭지 key_i(반전 자리)와 엘리엇 파동 끝 비교 → ('일치'|'부분'|'불일치', 근처 엘리엇 라벨)"""
    hi_end = 0 if p['up'] else 1                           # 상승 반전 = 저점 끝
    near = [e for e in ends if abs(e[0] - key_i) <= 3 and e[2] == hi_end]
    if not near:
        return '불일치', ''
    near.sort(key=lambda e: (e[3] != '인터미디에이트', abs(e[0] - key_i)))
    labs = [e[4] for e in near]
    ok = LOW_OK if p['up'] else HIGH_OK
    if any(e[1][-1:] in ok for e in near):
        return '일치', '·'.join(dict.fromkeys(labs))
    return '부분', '·'.join(dict.fromkeys(labs))


def key_point(p):
    """엘리엇과 비교할 반전 꼭지: 하모닉·ABCD·드라이브 = D(마지막), 헤드 앤 숄더 = 오른어깨, 삼각형 = E"""
    return p['pts'][-1][0]


def summarize(bars, pats, ew, recent=20):
    """종목 json 'cp'(최근 1년 패턴 최대 12개, 화면 표시) · 목록 'cpk'(최근 패턴 + 엘리엇 비교 + 지금 상태)"""
    tix = {b['time']: i for i, b in enumerate(bars)}
    ends = _ends(ew, tix)
    n = len(bars)
    cur = None
    for g, k, st in reversed((ew or {}).get('cur', [])):
        if g == '마이너':
            cur = k
    cp = []
    for p in pats:
        if p['i'] < n - 250:
            continue
        m, lab = ew_match(p, ends, key_point(p))
        x = {'k': p['k'], 'up': p['up'], 'd': bars[p['i']]['time'], 's': p['s'],
             'pts': [[bars[i]['time'], round(v, 4)] for i, v in p['pts']], 'ew': m, 'el': lab}
        if 'neck' in p:
            x['neck'] = [[bars[i]['time'], round(v, 4)] for i, v in p['neck']]
            x['tgt'] = round(p['tgt'], 4)
        if 'lines' in p:
            x['lines'] = [[[bars[i]['time'], round(v, 4)] for i, v in ln] for ln in p['lines']]
        cp.append(x)
    cp = cp[-12:]
    last = [p for p in pats if p['i'] >= n - recent]
    cpk = None
    if last:
        p = last[-1]
        m, lab = ew_match(p, ends, key_point(p))
        cu = (ew or {}).get('cur', [])
        mi = next((k for g, k, _ in cu if g == '마이너'), None)
        rows = dict((g, rows) for g, rows in (ew or {}).get('lv', []))
        live_up = None
        for g in ('마이너', '인터미디에이트'):                 # 큰 흐름 = 진행 중 인터미디에이트 방향(없으면 마이너) — 마이너 되돌림은 충돌로 안 봄
            for r in rows.get(g, []):
                if r[2]:
                    live_up = r[4]                          # 진행 중 파동 고점끝(1) = 상승 중
        now = '' if live_up is None else ('일치' if bool(live_up) == bool(p['up']) else '충돌')
        cpk = [sig_key(p), bars[p['i']]['time'], m, lab, mi or '', now]
    return cp, cpk


def hist_stats(H, closes, tix):
    """기록 H {날짜: [[id, 키, 비교]]} → {구분: {n, f5, f20, h20}} — 구분 = 엘리엇 일치·부분·불일치(상승·하락 방향별)"""
    acc = {}
    for d, rows in H.items():
        for i, k, m in rows:
            C = closes.get(i)
            t = tix.get(i, {}).get(d)
            if C is None or t is None:
                continue
            bear = k.endswith('↓')
            for h, key in ((5, 'f5'), (20, 'f20')):
                if t + h < len(C):
                    a = acc.setdefault(('↓' if bear else '↑') + m, {'f5': [], 'f20': []})
                    a[key].append((C[t + h] / C[t] - 1) * (-1 if bear else 1))
    out = {}
    for g, a in acc.items():
        v = a['f20'] or a['f5']
        out[g] = {'n5': len(a['f5']), 'n20': len(a['f20']),
                  'f5': round(sum(a['f5']) / len(a['f5']) * 100, 2) if a['f5'] else None,
                  'f20': round(sum(a['f20']) / len(a['f20']) * 100, 2) if a['f20'] else None,
                  'h20': round(sum(1 for x in a['f20'] if x > 0) / len(a['f20']) * 100, 1) if a['f20'] else None}
    return out
