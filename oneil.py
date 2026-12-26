"""오닐(CAN SLIM·공매도 투자 기법) 규칙 — 파이썬에서만 계산하고 결과를 데이터로 내보냄(화면은 표시만).

1) 시장 상태(지수): 분산일 누적 · 조정 · 반등 시도(n일째) · 반등 확인일(4일째 이후 +1.25%↑, 거래량 증가) → 상승 확인 · 압력 증가
2) 상대 강도(RS) 원점수: 최근 3·6·9·12개월 수익률(최근 분기 2배 가중) → 빌드에서 시장별 백분위 1~99
3) 바닥 패턴(주봉, 사용자 12/13 오닐 책 p122~173 기준): 손잡이 달린 컵 · 컵 · 이중 바닥(W, 손잡이) · 평평한 바닥 · 정방형 · 높이 치솟는 깃발형 · 오르막 모양 → 피벗·깊이·기간·몇 번째 바닥·점검 목록·상태
4) 신호(일봉, 검증 대상): 바닥돌파(피벗 돌파 + 거래량 +40%↑) · 50일↓(장기 상승 뒤 대량 거래 50일선 이탈) ·
   반등실패(50일선 이탈 뒤 50일선까지 반등했다 밀림) · 최후고점(상승 뒤 최대 주간 상승 + 200일선 과도 이격)
수치는 책의 기준을 그대로 쓰고 종목별 예외는 두지 않음.
"""
import math
from bisect import bisect_right

FTD_GAIN = 0.0125          # 반등 확인일 최소 상승률
CORR_DD = 0.08             # 조정 판정: 상승 이후 고점 대비 하락폭
RULE_V = 6                 # 묶음 규칙 버전(바뀌면 옛 묶음 기록을 버리고 최근 40영업일을 새 규칙으로 다시 계산)
PV_FAIL = 0.95             # 돌파 뒤 종가가 피벗 −5% 아래면 돌파 실패(사용자 12/25), 피벗~−5% = '피벗 아래'(② 피벗 근접)
BRK_VOL = 1.4              # 돌파 거래량: 50일 평균의 1.4배(+40%)
HND_GAP = 0.10             # 손잡이 고점은 전고점(컵 왼쪽 고점)보다 5~10% 낮음(사용자 12/26 메모) — 10% 이내까지 손잡이 달린 컵
CUP_FLAT = 0.5             # 넓고 평평한 바닥(사용자 12/26 그림): 컵 기간의 절반 이상을 깊이 아래 1/3 에서 보냄 — 그림 0.67, 자로 그은 V 자 0.33, 그 가운데
CUP_PEAK = 1 / 3           # 컵 안 봉우리: 깊이의 1/3 이상 올랐다가 1/3 이상 되밀리면 봉우리 — 그림 0개, 하나라도 있으면 컵 아님
CUP_DEPTH = 0.33           # 컵·이중 바닥 최대 깊이: 약세장도 33% 이내로 통일(사용자 12/26 '원칙 준수', 책의 약세장 40~50% 예외 안 씀)
CUP_WK = 5                 # 컵 최소 기간 5주(사용자 12/26 '몇 주 사이에도, 60주 이상도 — 2025년에는 5~7주 컵이 많았다', 옛 7주), 이중 바닥은 7주 그대로
REC_MIN = 1 / 3            # 너무 빠른 만회(사용자 12/26, 책 p158 뉴잉글랜드 누클리어): 회복 기간이 하락 기간의 1/3 미만이면 탈락 — 틀린 G 0.18(17개월을 3개월에), 맞는 K 0.65
HND_DAYS = 5               # 손잡이 최소 기간 1주(메모 '1~2주') — 그 전의 추세선 위 종가는 돌파로 안 봄
IX_CORR = 0.08             # 시장의 정상 조정 −8~−12%(사용자 12/26 메모) — 지수가 이만큼 빠졌을 때만 배수를 봄
IX_MULT = 2.5              # 성장주 조정 = 지수의 1.5~2.5배가 일반적, 2.5배 넘으면 주의(같은 메모)


def sma(x, n):
    out, s = [None] * len(x), 0.0
    for i, v in enumerate(x):
        s += v
        if i >= n:
            s -= x[i - n]
        if i >= n - 1:
            out[i] = s / n
    return out


def dist_days(C, V):
    """분산일(종가 0.2%↓ + 거래량 전일 초과) 표시와 최근 20거래일 누적(그날 종가 +5% 회복 시 소멸) — indicators.py 와 같은 정의."""
    n = len(C)
    dd = [i > 0 and C[i - 1] and C[i] <= C[i - 1] * 0.998 and V[i] > V[i - 1] for i in range(n)]
    cnt = []
    for i in range(n):
        k, hi = 0, -1e300
        for j in range(i, max(-1, i - 20), -1):
            if dd[j] and hi < C[j] * 1.05:
                k += 1
            hi = max(hi, C[j])
        cnt.append(k)
    return dd, cnt


# ---------- 1) 시장 상태 ----------
def market_state(bars):
    """지수 일봉 → 상태 기계. 반환 {'st','k'(반등 시도 일수),'since','ftd','dd','ma50','dd_pct','ev':[[날짜,종류,설명]]}"""
    n = len(bars)
    if n < 70:
        return None
    C = [b['close'] for b in bars]; L = [b['low'] for b in bars]; V = [b.get('volume') or 0 for b in bars]
    T = [b['time'] for b in bars]
    ma50 = sma(C, 50)
    ddf, ddn = dist_days(C, V)

    def dda(i, a):
        """i 날 분산일 누적 — 반등 확인일(a) 뒤의 것만(확인일 이전 분산일이 새 상승을 바로 조정으로 되돌리던 것, 12/25)"""
        k, h_ = 0, -1e300
        for j in range(i, max(a, i - 20), -1):
            if ddf[j] and h_ < C[j] * 1.05:
                k += 1
            h_ = max(h_, C[j])
        return k
    fi = -1                                                  # 마지막 반등 확인일 번호
    hasv = sum(1 for v in V[-60:] if v) > 40
    st = '상승 확인' if C[60] >= ma50[60] else '조정 중'
    hi, low, day1, since, ftd, ev = C[60], L[60], None, T[60], None, []
    for i in range(61, n):
        if st in ('상승 확인', '압력 증가'):
            hi = max(hi, C[i])
            nd = dda(i, fi)
            if C[i] <= hi * (1 - CORR_DD) or (C[i] < ma50[i] and nd >= 6):
                st, low, day1, since = '조정 중', L[i], None, T[i]
                ev.append([T[i], '조정', f'고점 대비 −{(1 - C[i] / hi) * 100:.1f}%' + (f' · 분산일 {nd}회·50일선 아래' if C[i] > hi * (1 - CORR_DD) else '')])
            else:
                nst = '압력 증가' if (nd >= 5 or C[i] < ma50[i]) else '상승 확인'
                if nst != st:
                    st, since = nst, T[i]
        elif st == '조정 중':
            low = min(low, L[i])
            if C[i] > C[i - 1]:
                st, day1, since = '반등 시도', i, T[i]
        elif st == '반등 시도':
            if L[i] < low:                                   # 반등 시도 실패(저점 깨짐)
                st, low, day1, since = '조정 중', L[i], None, T[i]
                ev.append([T[i], '실패', '반등 시도 저점 이탈'])
                continue
            k = i - day1 + 1
            g = C[i] / C[i - 1] - 1
            if k >= 4 and g >= FTD_GAIN and (not hasv or V[i] > V[i - 1]):
                st, hi, ftd, since, fi = '상승 확인', C[i], T[i], T[i], i
                ev.append([T[i], '확인일', f'반등 {k}일째 +{g * 100:.1f}%'])
    k = (n - day1) if st == '반등 시도' and day1 is not None else None
    peak = max(C[-63:])
    return {'st': st, 'k': k, 'since': since, 'ftd': ftd, 'dd': ddn[-1], 'ma50': C[-1] >= ma50[-1],
            'dd_pct': round((1 - C[-1] / peak) * 100, 1), 'ev': ev[-12:]}


# ---------- 2) 상대 강도 원점수 ----------
def rs_raw(C):
    n = len(C)
    if n < 130:
        return None
    r = lambda k: C[-1] / C[-1 - min(k, n - 1)] - 1
    return 0.4 * r(63) + 0.2 * r(126) + 0.2 * r(189) + 0.2 * r(252)


def pct_rank(vals):
    """{id: 원점수} → {id: 1~99}"""
    items = sorted((v, k) for k, v in vals.items() if v is not None)
    m = len(items)
    return {k: max(1, min(99, int(round((i + 1) / m * 99)))) for i, (_, k) in enumerate(items)} if m else {}


# ---------- 3) 바닥 패턴 ----------
def weekly(bars):
    import datetime as dt
    W = []
    for i, b in enumerate(bars):
        k = dt.date.fromisoformat(b['time']).isocalendar()[:2]
        if not W or W[-1]['k'] != k:
            W.append({'k': k, 'h': b['high'], 'l': b['low'], 'c': b['close'], 'v': b.get('volume') or 0, 'i0': i, 'i1': i, 'cl': [b['close']], 'dh': [b['high']], 'dl': [b['low']], 'hx': 0})
        else:
            w = W[-1]
            if b['high'] > w['h']:
                w['hx'] = len(w['cl'])                       # 주중 최고가 날(그 주 몇 번째 날)
            w['cl'].append(b['close']); w['dh'].append(b['high']); w['dl'].append(b['low'])
            w['h'] = max(w['h'], b['high']); w['l'] = min(w['l'], b['low']); w['c'] = b['close']
            w['v'] += b.get('volume') or 0; w['i1'] = i
    return W


BASE_MIN_WK = 5            # 바닥으로 셀 조정의 최소 기간(책: 평평한 모양 5~6주↑, 그 밖 7~8주↑ — 1~4주 조정은 바닥 아님)
BASE_MIN_DD = 0.10         # 바닥으로 셀 조정의 최소 깊이(책: 가장 얕은 평평한 모양·정방형 10~15%)


def stage(W, p, end=None):
    """몇 번째 바닥(사용자 12/13 오닐 책 기준): p(왼쪽 고점) 이전 상승(최근 2년 최저점 이후)에서
    고점 대비 10%↑ 빠지고 신고가를 되찾기까지 5주↑ 걸린 조정만 바닥으로 셈(짧은 급락은 바닥 아님).
    바닥 저점이 앞 바닥 저점을 깨면 처음부터 다시 셈(그 바닥 = 1번째, IBD 관행) — 지금 바닥(p~end)도 같은 검사."""
    lo = min(range(max(0, p - 104), p + 1), key=lambda x: W[x]['l'])
    k, hi, hx, mn, prev = 1, W[lo]['h'], lo, float('inf'), None
    for x in range(lo + 1, p + 1):
        if W[x]['h'] > hi:
            if mn < float('inf') and 1 - mn / hi >= BASE_MIN_DD and x - hx >= BASE_MIN_WK:
                k = 2 if prev is not None and mn < prev else k + 1
                prev = mn
            hi, hx, mn = W[x]['h'], x, float('inf')
        else:
            mn = min(mn, W[x]['l'])
    if end is not None and prev is not None and min(W[x]['l'] for x in range(p, end + 1)) < prev:
        return 1
    return min(k, 5)


def _ma10(W, x):
    """x 주까지 주간 종가 10주 평균(10주선)"""
    if x < 9:
        return None
    return sum(W[j]['c'] for j in range(x - 9, x + 1)) / 10


def _tight(W, a, z, n=3, tol=0.015):
    """a~z 주 안에 주간 종가가 n주 연속 1.5% 안에 머문 구간이 있는가(책: 몇 주 동안 주간 종가가 거의 변동이 없는 빡빡한 구간)"""
    for x in range(max(a, 0), z - n + 2):
        cs = [W[j]['c'] for j in range(x, x + n)]
        if min(cs) > 0 and max(cs) / min(cs) - 1 <= tol:
            return True
    return False


def _supply(W, p, pv):
    """매물 벽: 바닥 시작(p) 전 2년(104주) 안 주간 종가가 피벗 위였던 주 수(책: 2년 넘은 매물은 약함, 신고가 = 매물 없음)"""
    return sum(1 for x in range(max(0, p - 104), p) if W[x]['c'] > pv)


def _on_ma10(W, x, j):
    """x 주 j 번째 날의 저가가 그날 10주선(앞 9주 종가 + 그날 종가의 평균) 위인가 — 주말 값과만 비교하면 주중 이탈을 놓침(12/26 한온시스템 12/4)"""
    return x >= 9 and W[x]['dl'][j] >= (sum(W[y]['c'] for y in range(x - 9, x)) + W[x]['cl'][j]) / 10


def _handle(W, r, end, L, rng, dmax=0.15):
    """r(오른쪽 고점) 뒤 손잡이(r+1~end) 정보 — 책: 1~2주↑, 아래로 흘러내림(위로 올라가는 쐐기형 = 실패 잦음),
    강세장 고점 대비 10~15%(20~30% 는 문제), 컵 위쪽 절반, 10주선 위, 거래량 마름"""
    hd = end - r
    if hd < 1:
        return None
    lows = [W[x]['l'] for x in range(r + 1, end + 1)]
    hx = r + 1 + lows.index(min(lows))
    hl = min(lows + W[r]['dl'][W[r]['hx'] + 1:])             # 손잡이 고점 다음 날부터(같은 주에 빠진 것도 셈)
    hdep = 1 - hl / W[r]['h']
    # 손잡이는 10주선 위(사용자 12/26 필수 조건): 손잡이 모든 날의 저가 ≥ 그날 10주선(손잡이 고점 다음 날부터), 10주선을 못 구하면 불인정
    ma = all(_on_ma10(W, x, j) for x in range(r, end + 1) for j in range(W[r]['hx'] + 1 if x == r else 0, len(W[x]['dl'])))
    # 10주선 지지 = 필수 아님, 유리한 조건 표시(사용자 12/26 '가까울 필요는 없지만 그런 패턴이 유리'): 10주선이 손잡이 동안 오르고, 손잡이 저점이 손잡이 고점보다 10주선에 더 가까움
    m0, m1, mx = _ma10(W, r), _ma10(W, end), _ma10(W, hx)
    near = (hl - mx) / (W[r]['h'] - mx) if ma and W[r]['h'] > mx else None      # 0 = 10주선에 닿음, 1 = 손잡이 고점
    sup = bool(ma and m0 is not None and m1 > m0 and near is not None and near <= 0.5)
    wedge = hd >= 2 and hx == r + 1 and all(lows[i] >= lows[i - 1] for i in range(1, len(lows)))
    hv = W[hx]['v'] / (W[hx]['i1'] - W[hx]['i0'] + 1)        # 손잡이 저점 주의 하루 평균 거래량(마름 = 저점에서, 12/26 메모)
    return {'hd': hd, 'hdep': hdep, 'upper': hl > L + rng / 2, 'ma': ma, 'sup': sup, 'gap': hl / mx - 1 if mx else None,
            'wedge': wedge, 'hv': hv, 'ok': hdep <= dmax and hl > L + rng / 2 and ma}


def _peaks(h):
    """0(저점)~1(고점)로 잰 모양에서 큰 봉우리들의 위치: CUP_PEAK 이상 올랐다가 CUP_PEAK 이상 되밀린 꼭지"""
    out, up, ex, ei = [], False, h[0], 0
    for i, v in enumerate(h):
        if not up:
            if v < ex:
                ex = v
            elif v - ex >= CUP_PEAK:
                up, ex, ei = True, v, i
        elif v > ex:
            ex, ei = v, i
        elif ex - v >= CUP_PEAK:
            out.append(ei)
            up, ex = False, v
    return out


def _smooth(c):
    return [sum(c[max(0, i - 2):i + 3]) / len(c[max(0, i - 2):i + 3]) for i in range(len(c))]


def _w_shape(W, p, b2):
    """이중 바닥 W(사용자 12/26): 전고점~오른쪽 바닥(b2 주 = 최저) 사이에 큰 봉우리가 가운데 고점 하나뿐이고,
    왼쪽 바닥도 깊이 아래 1/3 안, 두 바닥 3주↑ 간격, 오른쪽 바닥이 더 낮음 → (왼쪽 바닥 주, 가운데 고점 값). 아니면 None"""
    wk = [x for x in range(p, b2 + 1) for _ in W[x]['cl']][W[p]['hx']:]
    dh = [v for x in range(p, b2 + 1) for v in W[x]['dh']][W[p]['hx']:]
    m = _smooth([v for x in range(p, b2 + 1) for v in W[x]['cl']][W[p]['hx']:])
    lo = min(m)
    if m[0] <= lo:
        return None
    h = [(v - lo) / (m[0] - lo) for v in m]
    pk = _peaks(h)
    if len(pk) != 1:
        return None
    k = pk[0]
    l = min(range(k), key=lambda i: h[i])                    # 왼쪽 바닥(5일 평균 최저 날)
    b1 = min((x for x in range(wk[l] - 1, wk[l] + 2) if p <= x <= wk[k]), key=lambda x: W[x]['l'])
    if h[l] > 1 / 3 or b2 - b1 < 3 or wk[k] >= b2 or W[b2]['l'] >= W[b1]['l']:
        return None
    return b1, max(dh[l + 1:max(i for i, x in enumerate(wk) if x < b2) + 1])


def _cup_shape(W, p, r):
    """컵 모양(사용자 12/26 그림 '넓고 평평한 바닥', V 자·봉우리 여러 개 = 컵 아님): 전고점 날~오른쪽 고점 날 일 종가(5일 평균)를
    저점 0 ~ 두 고점을 이은 선 1 로 재서 (아래 1/3 에 머문 날 비율, 컵 안 큰 봉우리 수, 통과 여부)"""
    c = [v for x in range(p, r + 1) for v in W[x]['cl']]
    c = c[W[p]['hx']:len(c) - len(W[r]['cl']) + W[r]['hx'] + 1]
    n = len(c)
    if n < 10:
        return 0.0, 0, False
    m = _smooth(c)
    lo = min(m)
    if min(m[0], m[-1]) <= lo:
        return 0.0, 0, False
    h = [(v - lo) / (m[0] + (m[-1] - m[0]) * i / (n - 1) - lo) for i, v in enumerate(m)]
    flat = sum(1 for v in h if v <= 1 / 3) / n
    k = len(_peaks(h))
    return flat, k, flat >= CUP_FLAT and k == 0


def _ascending(W, end):
    """오르막 모양(책 p154): 상승 중 10~20% 되돌림 3번, 고점·저점이 차례로 높아짐, 9~18주 — 피벗 = 세 번째 고점.
    주봉 고가·저가 10% 지그재그로 최근 18주 안 꼭지를 찾음."""
    s = max(0, end - 17)
    piv, d, ex, ei = [], 0, W[s]['h'], s       # d: 1 = 고점 찾는 중, -1 = 저점 찾는 중
    lo_, li = W[s]['l'], s
    for x in range(s, end + 1):
        h, l = W[x]['h'], W[x]['l']
        if d >= 0:
            if h >= ex:
                ex, ei = h, x
            elif l <= ex * 0.90:
                piv.append(('H', ei, ex)); d, ex, ei = -1, l, x
                continue
        if d <= 0 and d != 0:
            if l <= ex:
                ex, ei = l, x
            elif h >= ex * 1.10:
                piv.append(('L', ei, ex)); d, ex, ei = 1, h, x
    if d == -1:
        piv.append(('L', ei, ex))
    hs = [q for q in piv if q[0] == 'H']
    ls = [q for q in piv if q[0] == 'L']
    if len(hs) < 3 or len(ls) < 3:
        return None
    H3, L3 = hs[-3:], [q for q in ls if q[1] > hs[-3][1]][:3]
    if len(L3) < 3 or not all(H3[i][1] < L3[i][1] for i in range(3)) or not all(L3[i][1] < H3[i + 1][1] for i in range(2)):
        return None
    if not (H3[0][2] < H3[1][2] < H3[2][2] and L3[0][2] < L3[1][2] < L3[2][2]):
        return None
    dd = [1 - L3[i][2] / H3[i][2] for i in range(3)]
    if not all(0.10 <= x <= 0.20 for x in dd) or not (9 <= end - H3[0][1] + 1 <= 18):
        return None
    if max(W[x]['h'] for x in range(H3[2][1], end + 1)) > H3[2][2]:
        return None
    return {'p': H3[0][1], 'pv': H3[2][2], 'dd': dd}


def _rims(W, end):
    """컵 왼쪽 고점 후보: 최근 65주 안에서 그 뒤 고가가 모두 더 낮은 고점들(CUP_WK 주↑ 전, 최근 것부터) — 더 오래된 고점 아래에서 새로 만든 컵도 찾음"""
    out, h = [], 0
    for x in range(end, max(-1, end - 66), -1):
        if W[x]['h'] > h:
            h = W[x]['h']
            if end - x + 1 >= CUP_WK and (x == 0 or W[x - 1]['h'] < h):      # 앞 주보다도 높은 진짜 고점만(내려가는 중간은 전고점이 아님)
                out.append(x)
    return out


def find_base(W, end, bear=False):
    """_find_base + 컵 찾기(사용자 12/26 '이런 것을 찾아내는 것이 매우 중요'): 65주 최고점에서 잰 패턴이 손잡이 달린 컵이 아니면
    다른 왼쪽 고점에서도 컵을 찾음. 손잡이 달린 컵은 무엇보다 우선, 손잡이 전 컵은 다른 패턴이 없을 때만. 조건은 같음."""
    top = _find_base(W, end, bear)
    if top and top['k'] == '컵(손잡이 전)':
        top['rim'] = 1                                       # 손잡이가 있어야 매수점(사용자 12/26) → 손잡이 전 컵은 형성 중으로만
    if end < 12 or top and top['k'] == '손잡이 달린 컵':
        return top
    pre = None
    for p in _rims(W, end):
        bs = _find_base(W, end, bear, p)
        if bs and bs['k'] == '손잡이 달린 컵':
            return bs
        if bs and bs['k'] == '컵(손잡이 전)' and pre is None:
            pre = dict(bs, rim=1)                            # 만들어지는 중으로만 씀(손잡이가 없으므로 매수점·신호 없음)
    return top or pre


def _find_base(W, end, bear=False, p=None):
    """주봉 W 의 end 주까지 끝나는 바닥 패턴(가장 최근 것). 없으면 None. 수치 = 사용자 12/13 오닐 책(p122~173) 기준."""
    if end < 12:
        return None
    s0, own = max(0, end - 65), p is None
    p = max(range(s0, end + 1), key=lambda x: W[x]['h']) if p is None else p
    weeks = end - p + 1
    asc = _ascending(W, end)
    if weeks < 3 and not asc:
        return None
    H, L = W[p]['h'], min(W[x]['l'] for x in range(p, end + 1))
    depth = 1 - L / H
    pre = min(W[x]['l'] for x in range(max(0, p - 26), p + 1))
    up = H / pre - 1 if pre else 0
    b = min(range(p, end + 1), key=lambda x: W[x]['l'])
    vb = sum(W[x]['v'] for x in range(p, end + 1)) / (W[end]['i1'] - W[p]['i0'] + 1)     # 바닥 전체 하루 평균(주 중간이어도 같은 잣대)
    dmax = CUP_DEPTH                                         # 약세장 예외 없음(bear 는 호출 형식만 유지)
    hmax = 0.15                                              # 약세장 20% 예외 없음(사용자 12/26, 책 p158 I 지점 = 손잡이 −20% 라 틀린 매수)
    ck = [[f'이전 상승 +{up * 100:.0f}% (기준 30%↑)', up >= 0.30]]
    res = None
    # 높이 치솟는 깃발형(책 p146): 4~8주에 +100~120% 뒤 3~5주 10~25% 조정
    pre8 = min(W[x]['l'] for x in range(max(0, p - 8), p + 1))
    if H / pre8 - 1 >= 1.00 and 3 <= weeks <= 5 and depth <= 0.25:
        res = {'k': '높이 치솟는 깃발형', 'pv': H, 'ck': [[f'4~8주 +{(H / pre8 - 1) * 100:.0f}% (기준 100~120%↑)', True],
                                                   [f'조정 −{depth * 100:.0f}% (기준 10~25%)', 0.10 <= depth <= 0.25]]}
    elif asc:
        p = asc['p']
        H = W[p]['h']
        weeks = end - p + 1
        L = min(W[x]['l'] for x in range(p, end + 1))
        depth = max(asc['dd'])
        pre = min(W[x]['l'] for x in range(max(0, p - 26), p + 1))
        up = H / pre - 1 if pre else 0
        ck = [[f'이전 상승 +{up * 100:.0f}% (기준 30%↑)', up >= 0.30]]
        res = {'k': '오르막 모양', 'pv': asc['pv'],
               'ck': [['되돌림 3번 ' + '·'.join(f'−{x * 100:.0f}%' for x in asc['dd']) + ' (기준 각 10~20%)', True],
                      ['고점·저점 차례로 높아짐', True]]}
    elif weeks >= (7 if own else CUP_WK) and 0.12 <= depth <= dmax:
        rng = H - L
        r = max(range(b, end + 1), key=lambda x: W[x]['h'])
        rec = (W[r]['h'] - L) / rng if rng else 0
        # 이중 바닥(사용자 12/26): 오른쪽 바닥이 왼쪽 바닥보다 낮고, 봉우리는 가운데 고점 하나, 매수점 = W 의 가운데 고점까지 올라온 때
        w_ = _w_shape(W, p, b) if weeks >= 7 else None
        if w_:
            res = {'k': '이중 바닥', 'pv': w_[1], 'b2': b,
                   'ck': [[f'오른쪽 바닥이 왼쪽보다 낮음(−{(1 - W[b]["l"] / W[w_[0]]["l"]) * 100:.1f}%)', True],
                          ['가운데 고점 하나 = 매수점', True]]}
        elif r > p and (rec >= 0.85 or W[r]['h'] >= H * (1 - HND_GAP)) and (shp := _cup_shape(W, p, r))[2]:
            cs = [[f'넓고 평평한 바닥: 기간의 {shp[0] * 100:.0f}%를 아래 1/3 에서 (기준 50%↑, V자 33%)', True], ['컵 안 큰 봉우리 없음', True]]
            hh = _handle(W, r, end, L, rng, hmax)
            if hh and hh['ok']:
                res = {'k': '손잡이 달린 컵', 'pv': W[r]['h'], 'hs': r + 1, 'r': r,
                       'ck': cs + [[f'손잡이 {hh["hd"]}주 (기준 1~2주↑)', True],
                              [f'손잡이 고점 전고점 −{(1 - W[r]["h"] / H) * 100:.0f}% (기준 5~10% 낮음)', W[r]['h'] >= H * (1 - HND_GAP)],
                              [f'손잡이 −{hh["hdep"] * 100:.0f}% (기준 10~15% 이내)', True],
                              ['손잡이 위쪽 절반', hh['upper']], ['손잡이 흘러내림(쐐기형 아님)', not hh['wedge']],
                              ['손잡이 10주선 위', hh['ma']], [f'유리한 조건: 상승하는 10주선 가까이서 지지(손잡이 저점이 10주선 +{hh["gap"] * 100:.1f}%)', hh['sup']], ['손잡이 저점 거래량 마름', hh['hv'] < vb]]}
            elif rec >= 0.85 and (not hh or hh['hdep'] <= hmax and hh['upper']):   # 오른쪽 고점 뒤 다시 바닥으로 떨어졌으면 컵 아님
                res = {'k': '컵(손잡이 전)', 'pv': H, 'ck': cs + [
                                                           [f'오른쪽 회복 {rec * 100:.0f}%', rec >= 0.85]]}
        if res and (b - p) >= 26 and depth >= 0.30:      # 책 p157~158 뉴잉글랜드 누클리어: 너무 길고 느슨함 = 탈락(사용자 12/26 v6)
            res = None
    elif weeks == 4 and 0.10 <= depth <= 0.15:
        res = {'k': '정방형', 'pv': H, 'ck': [[f'4주 · 조정 −{depth * 100:.0f}% (기준 4~7주 · 10~15%)', True]]}
    elif weeks >= 5 and depth <= 0.15:
        res = {'k': '평평한 바닥', 'pv': H, 'ck': [[f'조정 −{depth * 100:.0f}% (기준 10~15% 이내)', True]]}
    if not res:
        return None
    if res['k'] in ('평평한 바닥', '정방형'):            # 책 p142: 평평한 모양은 앞 바닥 뒤 20%↑ 오른 다음
        ck = [[f'이전 상승 +{up * 100:.0f}% (기준 20%↑)', up >= 0.20]]
    stg = stage(W, p, end)
    sup = _supply(W, p, res['pv'])
    res.update({'p': p, 'end': end, 'wk': weeks, 'dp': round(depth * 100, 1), 'up': round(up * 100), 'stg': stg})
    lim = '33%' if res['k'] not in ('평평한 바닥', '정방형', '높이 치솟는 깃발형', '오르막 모양') else ''
    wk_lim = {'평평한 바닥': '5주↑', '정방형': '4~7주', '높이 치솟는 깃발형': '3~5주', '오르막 모양': '9~18주'}.get(res['k'], '5~65주' if '컵' in res['k'] else '7~65주')
    res['ck'] = ck + ([[f'깊이 −{depth * 100:.0f}% (기준 {lim} 이내)', depth <= dmax]] if lim else []) + res['ck'] + \
        [[f'{weeks}주 (기준 {wk_lim})', {'평평한 바닥': weeks >= 5, '정방형': 4 <= weeks <= 7, '높이 치솟는 깃발형': 3 <= weeks <= 5,
                                         '오르막 모양': 9 <= weeks <= 18}.get(res['k'], (CUP_WK if '컵' in res['k'] else 7) <= weeks <= 65)],
         ['유리한 조건: 단단하게 조여짐(주간 종가 3주 1.5% 안)', _tight(W, max(p, end - 9), end)],
         [f'매물 벽: 2년 안 피벗 위 마감 {sup}주' if sup else '매물 벽 없음(2년 안 피벗 위 마감 없음)', sup <= 4],
         [f'{stg}번째 바닥 (3번째↑ = 말기, 실패 위험)', stg <= 2]]
    return res


def _attempts(bars, C, W, bs):
    """이중 바닥: 두 번째 저점 뒤 피벗(가운데 고점) 돌파 시도를 처음부터 차례로 봄(12/25 — 이미 피벗 위인 종목의 돌파일이
    최근 주로 늦게 찍히던 것). 시도 = 종가 피벗 위 첫날, 실패 = 그 뒤 종가 −5% 아래 또는 저가 −8%.
    반환 (진행 중 돌파일 번호, 마지막 실패한 돌파일 번호)"""
    pv, w = bs['pv'], W[bs['b2']]
    z = min(range(w['i0'], w['i1'] + 1), key=lambda i: bars[i]['low'])
    bd = bad = None
    for i in range(z + 1, len(C)):
        if bd is None:
            if C[i] > pv:
                bd = i
        elif C[i] < pv * PV_FAIL or bars[i]['low'] <= pv * 0.92:
            bd, bad = None, bd
    return bd, bad


def _tline(bars, W, bs):
    """손잡이 달린 컵 매수선(사용자 12/26): 전고점과 손잡이 시작 고점을 이은 추세선 — 상승선이 이 선과 만나는 곳이 매수점.
    반환 (전고점 날 번호, 손잡이 고점 날 번호, i 번째 날의 선 값 함수)"""
    a, b = (max(range(W[x]['i0'], W[x]['i1'] + 1), key=lambda i: bars[i]['high']) for x in (bs['p'], bs['r']))
    ha, hb = bars[a]['high'], bars[b]['high']
    return a, b, lambda i: ha + (hb - ha) * (i - a) / (b - a)


def _line_attempts(bars, C, W, bs):
    """추세선 돌파 시도를 차례로 봄: 시작 = 손잡이 1주 뒤 종가가 선 위인 첫날, 실패 = 종가 −5% 아래 또는 저가 −8%(돌파한 날의 선 값 기준).
    반환 (진행 중 돌파일, 마지막 실패한 돌파일)"""
    a, b, ln = _tline(bars, W, bs)
    mid = (bars[a]['high'] + min(x['low'] for x in bars[a:b + 1])) / 2
    bd, bad, wx = None, None, bs['r']
    for i in range(b + 1, len(C)):
        if bars[i]['low'] <= mid:                            # 컵 아래쪽 절반으로 떨어짐 = 이 컵은 끝(다시 돌파로 안 봄)
            return None, bd if bd is not None else bad
        if bd is None:                                       # 돌파 전에 10주선을 깨면 지지 실패 = 매수점 없음
            while W[wx]['i1'] < i:
                wx += 1
            if not _on_ma10(W, wx, i - W[wx]['i0']):
                return None, bad
        if i < b + HND_DAYS:
            continue
        if bd is None:
            if C[i] > ln(i):
                bd = i
        elif C[i] < ln(bd) * PV_FAIL or bars[i]['low'] <= ln(bd) * 0.92:
            if max(x['high'] for x in bars[bd:i + 1]) > ln(bd) * 1.05:
                return None, bd                              # 매수 구간(+5%)을 넘겨 올랐다가 되밀림 = 이 손잡이는 끝(12/26 에어부산), 새 컵을 기다림
            bd, bad = None, bd
    return bd, bad


def _dry(bars, V, av50, b, end):
    """상승 직전 거래량 마름(사용자 12/26): 손잡이(b 다음 날~end) 최저가 날 앞뒤 하루씩(3일) 평균 거래량 ÷ 50일 평균. 1 미만 = 마름"""
    if end <= b:
        return None
    z = min(range(b + 1, end + 1), key=lambda i: bars[i]['low'])
    v = V[max(b + 1, z - 1):min(end, z + 1) + 1]
    return sum(v) / len(v) / av50[z] if av50[z] else None


def halted(bars):
    """거래정지로 봄: 최근 5거래일 거래량이 모두 0"""
    return len(bars) >= 5 and all(not (b.get('volume') or 0) for b in bars[-5:])


def _ix_mult(ix, s, e, depth):
    """바닥 깊이 ÷ 같은 기간(s~e) 지수 종가 최대 하락폭 → (배수, 지수 하락폭). 지수 조정이 8% 미만이면 None"""
    hi = dd = 0
    for b in ix:
        if s <= b['time'] <= e:
            hi = max(hi, b['close'])
            dd = max(dd, 1 - b['close'] / hi)
    return (depth / dd, dd) if dd >= IX_CORR else None


def _recovery(C, a, e):
    """전고점 날 a ~ e: (하락 일수, 회복 일수, 회복이 하락의 1/3 이상인가)"""
    lo = min(range(a, e + 1), key=lambda i: C[i])
    return lo - a, e - lo, e - lo >= (lo - a) * REC_MIN


def _rel(bars, ix, a, e):
    """a 날 → e 날 지수 대비 강도 변화(종목 ÷ 지수). 지수 날짜가 없으면 바로 앞 거래일 값"""
    def r(i):
        j = bisect_right(ix, bars[i]['time'], key=lambda b: b['time']) - 1
        return bars[i]['close'] / ix[j]['close'] if j >= 0 and ix[j]['close'] else None
    x, y = r(a), r(e)
    return y / x - 1 if x and y else None


def base_now(bars, bear=False, ix=None):
    """ix = 비교할 지수 일봉(있으면 '지수 조정의 n배' 점검을 더함). 현재 바닥 패턴과 상태. 최근 8주 안에 피벗을 돌파했으면 그 바닥 기준으로 돌파·매수 구간·확장·실패를 판정."""
    W = weekly(bars)
    n = len(W)
    if n < 20:
        return None
    C = [b['close'] for b in bars]; V = [b.get('volume') or 0 for b in bars]
    av50 = sma(V, 50)
    c = C[-1]
    cand, bad = None, None
    i8 = W[n - 9]['i0']                                      # 최근 8주
    BS = [find_base(W, n - 1 - back, bear) for back in range(9)]
    # 추세선을 이미 돌파해 오른 컵은 오른쪽 고점이 새로 잡혀 다른 모양으로 바뀌므로, 최근 8주 안 진행 중 돌파를 먼저 찾음
    for bs in BS:
        if bs and bs.get('r') is not None:
            bd = _line_attempts(bars, C, W, bs)[0]
            if bd is not None and bd >= i8:
                cand = (bs, bd); break
    for back, bs in enumerate(BS if not cand else []):
        e = n - 1 - back
        if not bs or bs.get('rim'):
            continue
        if bs.get('r') is not None:                          # 손잡이 달린 컵: 추세선 기준(진행 중 돌파는 위에서 찾음)
            bd, bad = _line_attempts(bars, C, W, bs)
            if bd is None and bad is not None and bad >= i8:
                cand = (bs, bad); break
            if back == 0 and bd is None:
                cand = (bs, None); break
            continue
        if bs.get('b2') is not None:
            bd, bad = _attempts(bars, C, W, bs)
            if bd is not None:
                if bd < i8:
                    return None                              # 돌파한 지 8주 넘음 = 지금 바닥 패턴 아님
                cand = (bs, bd); break
            if bad is not None and bad >= i8:
                cand = (bs, bad); break
        if back == 0 and c < bs['pv']:
            cand = (bs, None); break
        # back 주 전에 끝난 바닥: 그 뒤 피벗 돌파한 날 찾기
        i0 = W[e]['i1'] + 1 if back else None
        if back and bs.get('b2') is None and i0 < len(C):    # 이중 바닥은 위 돌파 시도 판정만 씀
            bd = next((i for i in range(i0, len(C)) if C[i] > bs['pv']), None)
            if bd is not None:
                cand = (bs, bd); break
    if not cand and BS[0] and BS[0].get('rim') and c < BS[0]['pv']:
        cand = (BS[0], None)
    if not cand:
        return None
    bs, bd = cand
    pv, dry, tl = bs['pv'], None, None
    if bs.get('r') is not None:                              # 매수점 = 돌파한 날(형성 중이면 오늘)의 추세선 값
        a_, b_, ln = _tline(bars, W, bs)
        x = bd if bd is not None else len(C) - 1
        pv = round(ln(x), 4)
        dry = _dry(bars, V, av50, b_, x - 1 if bd is not None else x)
        tl = [bars[a_]['time'], bars[a_]['high'], bars[b_]['time'], bars[b_]['high'], bars[x]['time'], pv]
        bs['ck'] = [c_ for c_ in bs['ck'] if c_[0] != '손잡이 저점 거래량 마름'] + \
            [[f'상승 직전 거래량 마름 {f"평균의 {dry * 100:.0f}%" if dry is not None else "-"} (기준 50일 평균 아래)', dry is not None and dry < 1]]
    out = {'k': bs['k'], 's': bars[W[bs['p']]['i0']]['time'], 'e': bars[W[bs['end']]['i1']]['time'], 'pv': pv,
           'dp': bs['dp'], 'wk': bs['wk'], 'stg': bs['stg'], 'up': bs['up'], 'ck': bs['ck'], 'stop': round(pv * 0.92, 4)}
    if tl:
        out['tl'] = tl                                       # 화면 추세선: [전고점 날, 값, 손잡이 고점 날, 값, 매수점 날, 값]
    a0, e0 = W[bs['p']]['i0'] + W[bs['p']]['hx'], bd if bd is not None else len(C) - 1
    if bs.get('b2') is not None or bs['k'] in ('손잡이 달린 컵', '컵(손잡이 전)'):
        dn, up_, rok = _recovery(C, a0, e0)                  # 너무 빠른 만회 = 탈락. 피벗이 먼 형성 중 이중 바닥은 아직 회복 중이라 표시만
        if not rok and (bd is not None or bs.get('b2') is None or pv / c - 1 <= 0.05):
            return None
        out['ck'] = out['ck'] + [[f'회복 {up_}일 / 하락 {dn}일 (기준 하락 기간의 1/3↑)', rok]]
    rel = _rel(bars, ix, a0, e0) if ix else None
    if rel is not None:
        out['ck'] = out['ck'] + [[f'상대강도: 바닥 시작 때보다 {rel * 100:+.0f}% (지수 대비, 기준 0↑)', rel >= 0]]
    im = _ix_mult(ix, out['s'], out['e'], bs['dp'] / 100) if ix else None
    if im:
        out['ck'] = out['ck'] + [[f'지수 조정(−{im[1] * 100:.0f}%)의 {im[0]:.1f}배 (기준 2.5배 이내)', im[0] <= IX_MULT]]
    if bs.get('hs') is not None:
        out['hs'] = bars[W[bs['hs']]['i0']]['time']
    if bd is None:
        out['st'] = '형성 중'
        out['ok'] = int(not tl or dry is not None and dry < 1)   # 손잡이 거래량이 마르지 않았으면 ② 피벗 근접에 넣지 않음
        out['gap'] = round((pv / c - 1) * 100, 1)
    else:
        vr = V[bd] / av50[bd] if av50[bd] else None
        out['bd'], out['bv'] = bars[bd]['time'], (round((vr - 1) * 100) if vr else None)
        out['ck'] = out['ck'] + [[f'돌파 거래량 {"+" if vr and vr >= 1 else ""}{out["bv"]}% (기준 +40%↑)', bool(vr and vr >= BRK_VOL)]]
        vok = bool(vr and vr >= BRK_VOL and (not tl or dry is not None and dry < 1))   # 돌파일 +40%↑ · 손잡이 컵은 상승 직전 마름까지
        low_after = min(b['low'] for b in bars[bd:])
        if low_after <= pv * 0.92 or c < pv * PV_FAIL or (bs.get('b2') is not None or tl) and bd == bad:
            out['st'] = '돌파 실패'
        elif c < pv:                                         # 돌파했다가 피벗 아래(−5% 이내)로 밀림 = 재돌파 대기
            out['st'], out['gap'] = '피벗 아래', round((pv / c - 1) * 100, 1)
        elif c <= pv * 1.05:
            out['st'] = '거래량 미달' if not vok else '상대강도 미달' if rel is not None and rel < 0 else '매수 구간'    # 거래량은 매수 판정의 필수 조건(사용자 12/26)
        else:
            out['st'] = f'확장 +{(c / pv - 1) * 100:.0f}%'
        out['ok'] = int(vok and bool(bs['ck'][0][1]) and not (rel is not None and rel < 0))   # 매수 조건: 돌파 거래량 +40%↑ · 이전 상승 기준 · 손잡이 컵은 상승 직전 거래량 마름
    return out


def cup_left(pat):
    """컵 찾기 목록(사용자 12/26): 만들어지는 중이거나 매수점 부근인 컵의 남은 조건 이름들. 컵이 아니거나 이미 확장·실패면 None"""
    if not pat or '컵' not in pat['k'] or pat['st'].startswith('확장') or pat['st'] == '돌파 실패':
        return None
    left = [] if pat.get('tl') else ['손잡이']
    for key, name in (('이전 상승', '이전 상승'), ('상승 직전 거래량 마름', '거래량 마름'), ('회복 ', '만회 속도'), ('상대강도', '상대강도'), ('돌파 거래량', '돌파 거래량')):
        if any(t.startswith(key) and not o for t, o in pat['ck']):
            left.append(name)
    if pat['st'] in ('형성 중', '피벗 아래'):
        left.append('추세선 돌파+거래량' if pat.get('tl') else '돌파+거래량')
    return left


# ---------- 4) 신호(검증 대상) ----------
def signals(bars, ix=None):
    """[(일봉 번호, 키)] — 바닥돌파 · 50일↓ · 반등실패 · 최후고점"""
    n = len(bars)
    if n < 120:
        return []
    C = [b['close'] for b in bars]; H = [b['high'] for b in bars]; V = [b.get('volume') or 0 for b in bars]
    ma50, ma200, av50 = sma(C, 50), sma(C, 200), sma(V, 50)
    out = []
    # 바닥돌파: 매주 '지난주까지의 바닥' 피벗을 이번 주에 거래량 +40%↑로 넘은 첫날(같은 피벗은 한 번)
    W = weekly(bars)
    seen = set()

    def good(bs, i):                                         # 책 p158: 너무 빠른 만회·바닥 시작 때보다 약한 상대강도의 돌파는 신호 아님
        a = W[bs['p']]['i0'] + W[bs['p']]['hx']
        if (bs.get('b2') is not None or '컵' in bs['k']) and not _recovery(C, a, i)[2]:
            return False
        rel = _rel(bars, ix, a, i) if ix else None
        return rel is None or rel >= 0
    for e in range(20, len(W)):
        bs = find_base(W, e - 1)
        if not bs or bs.get('rim') or (bs['p'], round(bs['pv'], 6)) in seen:
            continue
        if bs.get('r') is not None:                          # 손잡이 달린 컵: 추세선을 처음 넘은 날 + 거래량 증가 + 직전 마름
            _, b_, ln = _tline(bars, W, bs)
            i = next((x for x in range(b_ + HND_DAYS, W[e]['i1'] + 1) if C[x] > ln(x)), None)
            if i is not None:
                seen.add((bs['p'], round(bs['pv'], 6)))
                dry = _dry(bars, V, av50, b_, i - 1)
                if i >= W[e]['i0'] and av50[i] and V[i] >= BRK_VOL * av50[i] and dry is not None and dry < 1 and good(bs, i):
                    out.append((i, '바닥돌파'))
            continue
        for i in range(W[e]['i0'], W[e]['i1'] + 1):
            if C[i] > bs['pv'] and (i == 0 or C[i - 1] <= bs['pv']) and av50[i] and V[i] >= BRK_VOL * av50[i]:
                seen.add((bs['p'], round(bs['pv'], 6)))
                if good(bs, i):
                    out.append((i, '바닥돌파'))
                break
    # 50일↓: 50일선이 오르는 장기 상승 중(최근 60일 안 50일선 +15%↑ 이격) 대량 거래(1.4배↑)로 첫 이탈
    last50 = -99
    for i in range(60, n):
        if ma50[i] is None or ma50[i - 20] is None or not av50[i]:
            continue
        if C[i] < ma50[i] and ma50[i - 1] is not None and C[i - 1] >= ma50[i - 1] \
                and V[i] >= BRK_VOL * av50[i] and ma50[i] > ma50[i - 20] and i - last50 > 20 \
                and max(C[j] / ma50[j] for j in range(i - 60, i) if ma50[j]) >= 1.15:
            out.append((i, '50일↓')); last50 = i
            # 반등실패: 이탈 뒤 30일 안 고가가 50일선 2% 이내까지 반등했다가 종가가 다시 아래·하락 마감
            for j in range(i + 2, min(n, i + 31)):
                if ma50[j] and H[j] >= ma50[j] * 0.98 and C[j] < ma50[j] and C[j] < C[j - 1]:
                    out.append((j, '반등실패')); break
    # 최후고점: 52주 저점 대비 +80%↑ 상승 중, 이번 주 상승폭이 상승 구간 최대이고 200일선보다 50%↑ 위
    lastc = -99
    for e in range(30, len(W)):
        i = W[e]['i1']
        if ma200[i] is None:
            continue
        lo = min(range(max(0, e - 52), e + 1), key=lambda x: W[x]['l'])
        g = W[e]['c'] / W[e - 1]['c'] - 1
        if W[e]['c'] / W[lo]['l'] - 1 >= 0.80 and C[i] >= ma200[i] * 1.5 and e - lastc > 8 and g > 0 \
                and all(g >= W[x]['c'] / W[x - 1]['c'] - 1 for x in range(lo + 1, e)):
            out.append((i, '최후고점')); lastc = e
    out.sort()
    return out


def breadth(series):
    """같은 시장 종목들의 일봉 목록 → 50일선 위 비율(%) · 52주(최대 250일) 신고가·신저가 수"""
    a50 = nh = nl = tot = 0
    for b in series:
        if len(b) < 60:
            continue
        C = [x['close'] for x in b]
        m = sum(C[-50:]) / 50
        tot += 1
        a50 += C[-1] >= m
        w = b[-250:]
        nh += b[-1]['high'] >= max(x['high'] for x in w)
        nl += b[-1]['low'] <= min(x['low'] for x in w)
    return {'a50': round(a50 / tot * 100) if tot else None, 'nh': nh, 'nl': nl, 'n': tot}


# ---------- 5) 종목 5묶음 · 시계열 기록 · 성과 분석 ----------
GROUPS = [('B', '① 매수 구간'), ('M', '①△ 조건 미달'), ('N', '② 피벗 근접'), ('R', '③ 최근 바닥돌파'), ('S', '④ RS 주도주'), ('W', '⑤ 경고')]
WARN = ('최후고점', '50일↓', '반등실패')


def letters(st, gap, oskey, rs, up, ok=True, halt=False):
    """묶음 글자: B 매수 구간(돌파 거래량 +40%↑·이전 상승 기준 충족) · M 피벗~+5% 인데 그 조건 미달(거래량·상대강도 미달 포함) · N 피벗 근접(형성 중 5% 이내 · 돌파 뒤 피벗 아래 −5% 이내) · R 최근 10일 바닥돌파 · S RS 90↑·상승 추세 · W 경고"""
    if halt:                                                 # 거래정지 종목은 묶음에 넣지 않음
        return ''
    g = ''
    if st in ('매수 구간', '거래량 미달', '상대강도 미달'):
        g += 'B' if ok and st == '매수 구간' else 'M'
    if st == '피벗 아래' or st == '형성 중' and ok and gap is not None and gap <= 5:
        g += 'N'
    if oskey == '바닥돌파':
        g += 'R'
    if (rs or 0) >= 90 and up:
        g += 'S'
    if st == '돌파 실패' or oskey in WARN:
        g += 'W'
    return g


def day_state(b, C, adx, dr, osg, i, bear, ix=None):
    """i 번째 날 기준 상태(과거 다시 계산용): (패턴 상태, 피벗까지 %, 최근 10일 마지막 오닐 신호, RS 원점수, 상승 추세, 매수 조건 충족, 거래정지)"""
    pat = base_now(b[:i + 1], bear, ix)
    ks = [k for j, k in osg if i - 9 <= j <= i]
    up = adx[i] is not None and adx[i] >= 20 and dr[i] > 0
    return (pat['st'] if pat else None, pat.get('gap') if pat else None, ks[-1] if ks else None, rs_raw(C[:i + 1]), up,
            bool(pat and pat.get('ok')), halted(b[:i + 1]))


def group_stats(H, closes, tix, horizons=(3, 5, 10, 20)):
    """H = {날짜: {id: 묶음 글자}} 시계열 → 묶음별 편입 사건(전날 없던 묶음에 새로 들어온 날)의 이후 수익률·적중률·시장 기준 대비.
    closes[id] = 종가 목록, tix[id] = {날짜: 번호}. 시장 기준 = 같은 날짜들의 전 종목 평균."""
    dates = sorted(H)
    ev = {g: [] for g, _ in GROUPS}
    for p in range(1, len(dates)):
        cur, prev = H[dates[p]], H[dates[p - 1]]
        for id_, gs in cur.items():
            for g in gs:
                if g not in prev.get(id_, ''):
                    ev[g].append((id_, dates[p]))
    def fwd(id_, d, k):
        i = tix.get(id_, {}).get(d)
        C = closes.get(id_)
        return C[i + k] / C[i] - 1 if i is not None and C and i + k < len(C) and C[i] else None
    base = {}
    for k in horizons:
        v = [f for d in dates[1:] for id_ in closes if (f := fwd(id_, d, k)) is not None]
        base[k] = sum(v) / len(v) if v else None
    out = {}
    for g, _ in GROUPS:
        row = {'n': len(ev[g])}
        for k in horizons:
            v = [f for id_, d in ev[g] if (f := fwd(id_, d, k)) is not None]
            if v:
                avg = sum(v) / len(v)
                hit = sum(1 for x in v if (x < 0 if g == 'W' else x > 0)) / len(v)
                row[f'f{k}'] = [round(avg * 100, 2), round(hit * 100), len(v),
                                round((avg - base[k]) * 100, 2) if base[k] is not None else None]
        out[g] = row
    return {'g': out, 'base': {k: round(v * 100, 2) for k, v in base.items() if v is not None},
            'from': dates[0] if dates else None, 'days': len(dates)}
