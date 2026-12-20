"""차트 패턴(트레이딩뷰 '차트 패턴' 6종) 자동 탐지 + 엘리엇 파동과 비교 — 파이썬 전용(빌드), 화면은 표시만(사용자 12/5).

패턴: ABCD · XABCD 하모닉(가틀리·뱃·버터플라이·크랩) · 사이퍼 · 쓰리 드라이브 · 헤드 앤 숄더(역 포함) · 삼각형(수렴).
꼭지점 = 일봉 종가 지그재그(엘리엇 일봉 뼈대 CLOSE_SKEL 과 같음), 문턱 = 엘리엇 일봉 문턱(auto_th 1.5배·2~8%)과 그 2배 두 단계.
신호 날 = 미래를 보지 않고 패턴을 알 수 있는 첫날: 하모닉·ABCD·쓰리 드라이브 = 마지막 꼭지(D)에서 문턱만큼 되돌아 꼭지가 확정된 날,
헤드 앤 숄더 = 목선 종가 이탈, 삼각형 = 변 종가 이탈. → 일일 검증(앞·뒤 절반)에 들어가 패턴별 유효·약함·역효과가 매일 판정됨.
엘리엇 비교: 패턴 핵심 꼭지(D·머리 뒤 오른어깨·E) ±3거래일 안에 끝난 엘리엇 파동(인터미디에이트·마이너)이 있는지와 그 라벨 →
일치(반전 자리: 저점 = 2·4·C·E, 고점 = 5·B) / 부분(1·3·A 등 = 한 파동 되돌림 자리) / 불일치(엘리엇은 그 꼭지를 지나는 한 파동).
지금 상태 비교: 최근 20거래일 패턴 방향 ↔ 엘리엇 진행 중 인터미디에이트 방향(같음 = 일치, 다름 = 충돌)."""
import math

# 하모닉 = 사용자 12/13 원칙 문서 그대로(점 값은 ±0.03, 구간은 양끝 ±0.02 허용 — 종가 꼭지 오차) — 일반 가격 비율
#  가틀리: AB = XA 61.8% · BC = AB 61.8~78.6% · CD = BC 127~161.8% · D = XA 78.6%(그림)
#  버터플라이: AB = XA 78.6%(그림) · D = XA 127.2~161.8% 확장 · A~D 안 유효 ABCD(BC 38.2~88.6%·CD 161.8~261.8%) · BCD 시간 = XAB 시간의 61.8~161.8%
#  크랩: AB = XA 38.2~61.8% · BC = AB 38.2~88.6% · CD = BC 224~361.8%(문서 '9.64' 는 3.618 오기로 봄) · D = XA 161.8%(그림)
#  박쥐: AB = XA 38.2~50% · BC = AB 38.2~88.6% · CD = BC 161.8~261.8% · D = XA 88.6%(그림)
HARM = {   # 이름: (AB/XA, BC/AB, CD/BC, AD/XA)
    '가틀리': ((.588, .648), (.598, .806), (1.25, 1.638), (.756, .816)),
    '뱃': ((.362, .52), (.362, .906), (1.598, 2.638), (.856, .916)),
    '버터플라이': ((.756, .816), (.362, .906), (1.598, 2.638), (1.25, 1.638)),
    '크랩': ((.362, .638), (.362, .906), (2.22, 3.638), (1.588, 1.648)),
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


HARM_C = {'가틀리': (.618, .786), '뱃': (.5, .886), '버터플라이': (.786, 1.27), '크랩': (.55, 1.618)}   # 이상값(B = AB/XA, D = AD/XA) — 여러 개 맞을 때 가까운 것
def find_xabcd(bars, th):
    """XABCD 하모닉·사이퍼(사용자 12/13 '나타난 패턴을 못 찾으면 안 된다'): 촘촘한 종가 지그재그(문턱 ×0.5) 꼭지 중
    X 저점 → A 고점 → B 저점 → C 고점 → D 저점을 연속 꼭지가 아니어도 고름 — 단 각 꼭지는 그 다리의 극점
    (D = C~D 최저, C = B~D 최고, B = A~C 최저, A = X~B 최고, X = X~A 최저)이라 사이 흔들림이 있어도 구조는 같음.
    비율 = 일반 가격(트레이딩뷰·피보나치 표준), XA 폭 ≥ 문턱. 신호 봉 = D 가 촘촘한 문턱만큼 되돌아 확정된 날(미래 안 봄).
    D 하나에 가장 이상값에 가까운 해석 하나."""
    C = [b['close'] for b in bars]
    n = len(C)
    P = zz(C, th * 0.5)
    out, used = [], set()

    def counter(i, j, up):
        """i~j 다리 안 가장 큰 반대 움직임(상승 다리 = 고점 뒤 눌림, 하락 다리 = 저점 뒤 반등)"""
        m, ex = 0.0, C[i]
        for k in range(i, j + 1):
            if up:
                ex = max(ex, C[k]); m = max(m, ex - C[k])
            else:
                ex = min(ex, C[k]); m = max(m, C[k] - ex)
        return m

    for e, (di, dk, Dv, dconf) in enumerate(P):
        if dk != 'L' or di < n - 300:
            continue
        best = None
        # C 후보: D 앞 고점, D 가 C~D 최저(그보다 낮은 저점 만나면 멈춤), C = B~D 최고 → 뒤로 가며 신고점만
        hiC = -1
        for c in range(e - 1, -1, -1):
            if P[c][1] == 'L' and P[c][2] < Dv:
                break
            if P[c][1] != 'H' or P[c][2] <= hiC:
                continue
            hiC = Cv = P[c][2]
            loB = float('inf')
            for bq in range(c - 1, -1, -1):
                if P[bq][1] == 'H' and P[bq][2] > Cv:
                    break
                if P[bq][1] != 'L' or P[bq][2] >= loB:
                    continue
                loB = Bv = P[bq][2]
                hiA = -1
                for aq in range(bq - 1, -1, -1):
                    if P[aq][1] == 'L' and P[aq][2] < Bv:
                        break
                    if P[aq][1] != 'H' or P[aq][2] <= hiA:
                        continue
                    hiA = Av = P[aq][2]
                    loX = float('inf')
                    for xq in range(aq - 1, -1, -1):
                        if P[xq][1] == 'H' and P[xq][2] > Av:
                            break
                        if P[xq][1] != 'L' or P[xq][2] >= loX:
                            continue
                        loX = Xv = P[xq][2]
                        if di - P[xq][0] > 250 or Av / Xv - 1 < th:
                            continue
                        xa, ab, bc, cd = Av - Xv, Av - Bv, Cv - Bv, Cv - Dv
                        if xa <= 0 or ab <= 0 or bc <= 0 or cd <= 0:
                            continue
                        if (P[xq][0], P[aq][0], P[bq][0], P[c][0]) in used:
                            continue                       # 같은 X·A·B·C 는 처음 확정된 D 한 번만(더 낮은 D 로 다시 세지 않음)
                        ix, ia, ib, ic = P[xq][0], P[aq][0], P[bq][0], P[c][0]
                        lim = min(ab, bc)                  # 다리 안 반대 움직임이 BC(·AB) 보다 크면 그 다리는 한 다리가 아님(12/13 코스맥스 크랩)
                        if counter(ix, ia, True) >= lim or counter(ia, ib, False) >= lim or \
                                counter(ib, ic, True) >= bc * 0.618 or counter(ic, di, False) >= lim:
                            continue
                        r1, r2, r3, r4 = ab / xa, bc / ab, cd / bc, (Av - Dv) / xa
                        pts = [(P[q][0], P[q][2]) for q in (xq, aq, bq, c, e)]
                        for nm, (q1, q2, q3, q4) in HARM.items():
                            if nm == '버터플라이' and not _in((di - ib) / max(1, ib - ix), (.618, 1.618)):
                                continue
                            if _in(r1, q1) and _in(r2, q2) and _in(r3, q3) and _in(r4, q4):
                                sc = abs(r1 - HARM_C[nm][0]) + abs(r4 - HARM_C[nm][1])
                                if best is None or sc < best[0]:
                                    best = (sc, nm, pts, {'ab': round(r1, 3), 'bc': round(r2, 3), 'cd': round(r3, 3), 'd': round(r4, 3)})
                        xc = Cv - Xv
                        if Cv > Av and _in(r1, CYPHER[0]) and _in(xc / xa, CYPHER[1]) and _in((Cv - Dv) / xc, CYPHER[2]):
                            sc = abs((Cv - Dv) / xc - .786) + abs(xc / xa - 1.272)
                            if best is None or sc < best[0]:
                                best = (sc, '사이퍼', pts, None)
        if best:
            out.append({'k': best[1], 'up': 1, 'pts': best[2], 'i': dconf, **({'hx': best[3]} if best[3] else {})})
            used.add(tuple(q[0] for q in best[2][:4]))
    return out


def detect(bars, th):
    """두 단계 문턱(작은 꼭지·큰 꼭지)으로 찾아 신호 봉 기준으로 합침(같은 패턴·같은 날은 큰 단계 우선)."""
    res = {}
    for s, t in ((1, th), (2, th * 2)):
        for p in find(bars, t):
            p['s'] = s
            res[(p['k'], p['i'], p['up'])] = p
    for p in find_xabcd(bars, th):                         # XABCD 는 한 번(연속 아닌 꼭지까지 고르므로 문턱 단계 불필요)
        p['s'] = 1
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
        if 'hx' in p:
            x['hx'] = dict(p['hx'])                        # 하모닉 비율 {ab, bc, cd, d}(모두 원칙 범위 안)
            # D 추적(사용자 12/13 'D 는 시계열로 트래킹 보정'): 신호 뒤 오늘까지 D 보다 낮은 종가가 나오면 그 저점으로 D 비율 다시 계산 —
            # 그 패턴 D 범위 안 = 'D 보정'(새 D), 범위 밖 = '범위 이탈'(처음 이탈한 날). 매 빌드 다시 셈
            (ix, Xv), (ia, Av) = p['pts'][0], p['pts'][1]
            di, Dv = p['pts'][-1]
            lo_i = min(range(di, n), key=lambda j: bars[j]['close'])
            lo = bars[lo_i]['close']
            if lo < Dv and Av > Xv:
                d2 = (Av - lo) / (Av - Xv)
                rng_d = HARM[p['k']][3] if p['k'] in HARM else None
                if rng_d and _in(d2, rng_d):
                    x['hx']['trk'] = ['보정', bars[lo_i]['time'], round(lo, 4), round(d2, 3)]
                else:
                    lim = Av - (rng_d[1] if rng_d else 1) * (Av - Xv)
                    j = next((j for j in range(di, n) if bars[j]['close'] < lim), lo_i)
                    x['hx']['trk'] = ['이탈', bars[j]['time'], round(lo, 4), round(d2, 3)]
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


def adx_d(bars, pats, r, recent=10):
    """ADX+D 탭(사용자 12/20): 상승 패턴 D 날 ADX 수준 + D 뒤 3일 부호 ADX 기울기 → 최근 진입 후보.
    전 종목 2년 검증(3,568종목·상승 패턴 16,560건, 진입 = max(신호일, D+3) 종가, 20일 시장 대비 초과):
      최적 = D 날 ADX < 20 · D→D+3 부호 ADX +5~10 (+1.27, 앞 +0.61 / 뒤 +1.60, n 1,607)
      양호 = D 날 부호 ADX −20~0 · 기울기 0~10 (+0.44~+1.60, 앞·뒤 모두 +)
      피함 = D 날 ADX ≥ 25 · D 날 부호 ADX ≥ 20 · D 뒤 3일 ADX +3↑ (−1 ~ −4) → 목록에서 뺌
    진입일이 최근 recent 거래일 안인 것만, 종목당 하나(최적 우선·최근 진입).
    → [등급, 패턴키, D일, 진입일, D ADX, D 부호ADX, 3일 Δ부호ADX, 3일 ΔADX, 진입가, 진입 후 %, 진입 후 거래일]"""
    A, sg, n = r['adx'], r['sgn'], len(bars)
    C = [b['close'] for b in bars]
    best = None
    for p in pats:
        if not p['up']:
            continue
        d = p['pts'][-1][0]
        if d + 3 >= n or A[d] is None or A[d + 3] is None:
            continue
        e = max(p['i'], d + 3)
        if e < n - recent or e >= n:
            continue
        a0, s0 = A[d], sg(d)
        ds, da = sg(d + 3) - s0, A[d + 3] - A[d]
        if a0 >= 25 or s0 >= 20 or da >= 3:
            continue
        if a0 < 20 and 5 <= ds < 10:
            g = '최적'
        elif -20 <= s0 < 0 and 0 <= ds < 10:
            g = '양호'
        else:
            continue
        key = (g == '최적', e)
        if best is None or key > best[0]:
            best = (key, [g, sig_key(p), bars[d]['time'], bars[e]['time'], round(a0, 1), round(s0, 1), round(ds, 1), round(da, 1),
                          C[e], round((C[-1] / C[e] - 1) * 100, 1) if C[e] else None, n - 1 - e])
    return best[1] if best else None
