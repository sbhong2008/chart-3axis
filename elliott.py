"""엘리엇 파동 엔진 v2 — 기본 원칙으로 다시 씀(사용자 12/13). 파이썬에서만 계산하고 결과를 종목 데이터(ew)로 내보냄.
옛 엔진(v1, 11월~12/12 규칙 묶음)은 research/elliott_v1.py 에 비교용으로 보관.

원칙(사용자 12/13 — 기존 규칙과 충돌하면 이 규칙 우선):
- 등급 = 기간으로 정함(한 파동이 이 기간을 넘게 길게 해석되지 않음):
    마이너(청색) 1~5 거래일 · 인터미디에이트(녹색) 1~5 주(5~25 거래일) · 프라이머리(적색) 1~5 개월(주봉 4~22 주)
    · 사이클(검정) 1~10 년(종목 자체 주봉 장기 흐름).
- 한 파동이 자기 등급 기간 상한을 넘으면 연장 파동: 같은 등급 크기의 하위 마디(충격 5·조정 3 …)로 나눠 'M3-1' 처럼 표기
  (진행 중이면 다음 파동이 확인될 때 다시 해석 — 매 빌드 처음부터 다시 셈).
- 프랙탈 구조(원칙 그림): 충격 = 하위 5개(1·3·5 = 충격, 2·4 = 조정), 지그재그 = 5-3-5, 플랫 = 3-3-5,
  삼각형 = 3-3-3-3-3(A~E), 이중 콤보 W·X·Y, 삼중 콤보 W·X·Y·X·Z, 대각 삼각형(1·5·A·C 자리, 3-3-3-3-3).
- 3대 규칙(어기면 그 해석 불가): 2파는 1파 시작을 넘지 않음 · 3파는 1·3·5 중 가장 짧지 않음 · 4파는 1파 영역 침범 불가
  (대각 삼각형만 예외). 5파는 3파 끝을, C는 A 끝을 넘음(일 종가).
- 꼭지 = 일 종가(주봉은 주중 최고·최저 종가, 그 날짜가 경계).
- 해석은 마지막 확정 종가까지. 마지막(진행 중) 파동은 진행을 보며 결정: 새 반대 파동은 앞 파동을 23.6% 이상 되돌리거나
  자기 등급 기간 하한을 채워야 인정, 아니면 앞 파동이 이어짐(기간 상한을 넘으면 연장).
"""
import bisect
import math
import statistics

POS = ['1', '2', '3', '4', '5', 'A', 'B', 'C']
DEG = {
    '마이뉴트': (['i', 'ii', 'iii', 'iv', 'v'], ['a', 'b', 'c', 'd', 'e', 'x', 'w', 'y', 'z']),
    '마이너': (['1', '2', '3', '4', '5'], ['A', 'B', 'C', 'D', 'E', 'X', 'W', 'Y', 'Z']),
    '인터미디에이트': (['(1)', '(2)', '(3)', '(4)', '(5)'], ['(A)', '(B)', '(C)', '(D)', '(E)', '(X)', '(W)', '(Y)', '(Z)']),
    '프라이머리': (['①', '②', '③', '④', '⑤'], ['Ⓐ', 'Ⓑ', 'Ⓒ', 'Ⓓ', 'Ⓔ', 'Ⓧ', 'Ⓦ', 'Ⓨ', 'Ⓩ']),
    '사이클': (['I', 'II', 'III', 'IV', 'V'], ['A', 'B', 'C', 'D', 'E', 'X', 'W', 'Y', 'Z']),
}
ORDER = ['사이클', '프라이머리', '인터미디에이트', '마이너', '마이뉴트']
UNIT_K = 0.5            # (build.py nodiv 호환) 단위 다리 문턱 배수
CLOSE_SKEL = True

# 등급 기간(봉 수): 일봉 = 거래일, 주봉 = 주
D_LEVELS = [('프라이머리', 21, 105), ('인터미디에이트', 5, 25), ('마이너', 1, 5)]
W_LEVELS = [('사이클', 52, 520), ('프라이머리', 4, 22)]   # 주봉에선 프라이머리가 가장 작은 등급(안 구조는 일봉으로 다시 셈)
WK_PIV = 1.5            # 주봉 꼭지 문턱 = 주간 종가 변화 중앙값 × 1.5
DC_N = 900              # 주봉 상태에 남길 최근 일 종가 수(창 앞에서 시작한 프라이머리도 시작부터 셈)
EXT_DEPTH = 2           # 연장 안 연장(예: P3-3-1)까지 — 사이클 10년 = 프라이머리 5개월 × 5 × 5
EXT_MAX = 5             # 연장 파동 = 같은 등급 마디 최대 5개 크기까지
CONFIRM = 0.236         # 진행 중 새 파동 인정: 앞 파동 23.6% 되돌림(또는 기간 하한 충족)
LEAF_K = 1.0            # 가장 작은 등급 한 파동 안 역방향 움직임 감점(크면 그 자리가 파동 경계여야 함)
MIN_TOL = 0.6           # 기간 하한 허용(하한의 60% 미만은 불가)
DUR_K = 8.0             # 기간 하한 미달 감점
EXT_PEN = 0.6           # 연장 해석 감점(단순한 해석 우선)
FIB_B = 0.3             # 피보나치 지침 가점
LONG_PEN = 8.0          # 가장 작은 등급이 기간 상한을 넘는데 연장으로도 못 나눔
OVER_PEN = 2.0          # 기간 상한 넘는 파동을 연장으로 못 나눠 아래 등급으로 바로 셀 때(상한 대비 배수당)
LONG_FEW = 0.5          # 가장 작은 등급이 상한을 넘지만 안에 꼭지가 없음(일 종가로 하위가 안 보임 = 보이지 않는 연장)
UNDIV_FEW = 2.0         # 하위로 못 나눴지만 안 꼭지가 모자람
UNDIV_PEN = 15.0        # 하위로 끝내 못 나눈 파동
RELAX_PEN = 6.0         # 규칙을 지키는 해석이 없을 때만: 규칙 하나 어길 때마다 감점(규칙 위반 표시에 걸림)

# 패턴: (하위 종류, 표기, 감점)
PAT = {
    'imp': (('impD', 'cor', 'imp', 'corT', 'impD'), '12345', 0.0),
    'diag': (('zzk', 'zzk', 'zzk', 'zzk', 'zzk'), '12345', 0.8),   # 대각 다섯 자리 = 지그재그·이중 지그재그만(원칙, 사용자 12/16)
    'zz': (('impD', 'cor', 'impD'), 'ABC', 0.0),
    'flat': (('cor', 'corT', 'impD'), 'ABC', 0.1),
    'tri': (('cor', 'cor', 'cor', 'cor', 'cor'), 'ABCDE', 0.5),
    'wxy': (('cor', 'corT', 'corT'), 'WXY', 1.0),
    'wxyxz': (('cor', 'corT', 'cor', 'corT', 'corT'), 'WXYXZ', 2.0),
    'dzz': (('zz0', 'cor', 'zz0'), 'WXY', 1.0),   # 이중 지그재그(대각 자리)
}
KIND = {
    'imp': ('imp',), 'impD': ('imp', 'diag'),
    'zz0': ('zz',), 'zzk': ('zz', 'dzz'), 'cor': ('zz', 'flat', 'wxy', 'wxyxz'), 'corT': ('zz', 'flat', 'tri', 'wxy', 'wxyxz'),
    'any': ('imp', 'diag', 'zz', 'flat', 'tri', 'wxy', 'wxyxz'),
}
MOTIVE = ('imp', 'diag')


def sym(deg, key):
    imp, cor = DEG[deg]
    return imp[int(key) - 1] if key.isdigit() else cor['ABCDEXWYZ'.index(key)]


def _unsym(deg, lab):
    imp, cor = DEG[deg]
    if lab in imp:
        return str(imp.index(lab) + 1)
    if lab in cor:
        return 'ABCDEXWYZ'[cor.index(lab)]
    return None


# ---------- 보조(빌드 호환) ----------
def zigzag(H, L, th):
    n = len(H)
    if n < 3:
        return []
    P, dn, ei = [], 0, 0
    for i in range(1, n):
        if dn >= 0:
            if H[i] >= H[ei]:
                dn = dn or 1
                ei = i
            elif L[i] <= H[ei] * (1 - th):
                P.append((ei, 'H', H[ei])); dn = -1; ei = i
        else:
            if L[i] <= L[ei]:
                ei = i
            elif H[i] >= L[ei] * (1 + th):
                P.append((ei, 'L', L[ei])); dn = 1; ei = i
    if P and P[0][0] > 0:
        f = P[0]
        if f[1] == 'H':
            j = min(range(0, f[0]), key=lambda k: L[k]); P.insert(0, (j, 'L', L[j]))
        else:
            j = max(range(0, f[0]), key=lambda k: H[k]); P.insert(0, (j, 'H', H[j]))
    if P:
        lt = 'L' if P[-1][1] == 'H' else 'H'
        if ei > P[-1][0]:
            P.append((ei, lt, L[ei] if lt == 'L' else H[ei]))
    return P


def auto_th(H, L, C, k, lo, hi):
    r = [(h - l) / c for h, l, c in zip(H[-250:], L[-250:], C[-250:]) if c]
    return max(lo, min(hi, k * statistics.median(r))) if r else lo


def _fine_units(C, s, e, up, th, must=()):
    """봉 s~e(방향 up) 안 종가 지그재그(문턱 th) 다리 — 못 나누면 None (build.py nodiv 호환)"""
    d = 1 if up else -1
    pts, ext = [s], s
    for i in range(s + 1, e + 1):
        if d * (C[i] - C[ext]) >= 0:
            ext = i
        elif d * (C[i] - C[ext]) <= -th * C[ext]:
            pts.append(ext)
            d, ext = -d, i
    if (d == 1) != up or ext != e:
        return None
    pts.append(e)
    return [{'s': a, 'e': b, 'up': C[b] > C[a]} for a, b in zip(pts, pts[1:])]


def weekly(bars):
    """일봉 → 주봉: 주중 최고·최저 종가와 그 날짜(경계 날짜)"""
    import datetime as dt
    W = []
    for b in bars:
        y, w, _ = dt.date.fromisoformat(b['time']).isocalendar()
        c = b['close']
        if not W or W[-1]['k'] != (y, w):
            W.append({'k': (y, w), 'hc': c, 'lc': c, 'hcd': b['time'], 'lcd': b['time'], 'close': c})
        else:
            x = W[-1]
            if c >= x['hc']:
                x['hc'], x['hcd'] = c, b['time']
            if c <= x['lc']:
                x['lc'], x['lcd'] = c, b['time']
            x['close'] = c
    return W


# ---------- 꼭지(종가 지그재그, 아주 작은 문턱) ----------
def pivots(H, L, th):
    """H·L = 봉별 최고·최저 종가. 문턱 th(비율) 이상 꺾인 곳마다 꼭지 → [(봉, 1 고점/-1 저점)], 마지막 = 진행 중 극점"""
    n = len(H)
    if n < 2:
        return []
    P, d, hi_i, lo_i, ei = [], 0, 0, 0, 0
    for i in range(1, n):
        if d == 0:
            if H[i] > H[hi_i]:
                hi_i = i
            if L[i] < L[lo_i]:
                lo_i = i
            if hi_i > lo_i and H[hi_i] >= L[lo_i] * (1 + th):
                P.append((lo_i, -1)); d, ei = 1, hi_i
            elif lo_i > hi_i and L[lo_i] <= H[hi_i] * (1 - th):
                P.append((hi_i, 1)); d, ei = -1, lo_i
        elif d == 1:
            if H[i] >= H[ei]:
                ei = i
            elif L[i] <= H[ei] * (1 - th):
                P.append((ei, 1)); d, ei = -1, i
        else:
            if L[i] <= L[ei]:
                ei = i
            elif H[i] >= L[ei] * (1 + th):
                P.append((ei, -1)); d, ei = 1, i
    if d:
        P.append((ei, d))
    # 고치기: 한 봉에 최고·최저 종가가 함께 있는 주봉에서 순서가 애매해 꼭지가 진짜 극점이 아닐 수 있음 → 이웃 꼭지 사이 극점으로 옮김
    for _ in range(3):
        ch = False
        for k in range(len(P)):
            i, t = P[k]
            a0 = P[k - 1][0] + 1 if k > 0 else 0
            b0 = P[k + 1][0] - 1 if k + 1 < len(P) else n - 1
            if a0 > b0:
                continue
            j = max(range(a0, b0 + 1), key=lambda q: H[q]) if t == 1 else min(range(a0, b0 + 1), key=lambda q: L[q])
            if (H[j] > H[i]) if t == 1 else (L[j] < L[i]):
                P[k] = (j, t); ch = True
        if not ch:
            break
    return P


class _RM:
    """구간 최고(H)·최저(L) — 희소표"""
    def __init__(self, H, L):
        self.H, self.L = [list(H)], [list(L)]
        n, k = len(H), 1
        while (1 << k) <= n:
            h0, l0, s = self.H[-1], self.L[-1], 1 << (k - 1)
            self.H.append([max(h0[i], h0[i + s]) for i in range(n - (1 << k) + 1)])
            self.L.append([min(l0[i], l0[i + s]) for i in range(n - (1 << k) + 1)])
            k += 1

    def hi(self, a, b):
        k = (b - a + 1).bit_length() - 1
        return max(self.H[k][a], self.H[k][b - (1 << k) + 1])

    def lo(self, a, b):
        k = (b - a + 1).bit_length() - 1
        return min(self.L[k][a], self.L[k][b - (1 << k) + 1])


# ---------- 패턴 규칙(가격 = 방향 d 로 정규화한 x) ----------
def _rules(pat, x, live, relax=False):
    if not relax:
        return _rules0(pat, x, live)
    if relax:
        r = _rules0(pat, x, live)
        if r is not None:
            return r
        return None if not _alt_ok(x, live) else -RELAX_PEN


def _alt_ok(x, live):
    m = len(x) - 1
    for i in range(m):
        s = x[i + 1] - x[i]
        want = 1 if i % 2 == 0 else -1
        if s * want <= 0 and not (live and i + 1 == m and s == 0):
            return False
    return True


def _rules0(pat, x, live):
    """x = [x0..xm] 하위 끝 가격(d 곱함, 로그), live = 마지막 값이 진행 중(유리한 극점)
    → None(위반) 또는 가점. '도달' 규칙(3파가 1파 끝 넘음 등)은 진행 중 마지막 값엔 안 따짐"""
    m = len(x) - 1
    last = m if live else -1
    b = 0.0
    seg = [x[i + 1] - x[i] for i in range(m)]
    # 방향 교대: 0,2,4 번째 = +, 1,3 = − (진행 중 마지막은 아직 반대 꼭지 못 감 = 0 허용)
    for i, s in enumerate(seg):
        want = 1 if i % 2 == 0 else -1
        if s * want <= 0 and not (i + 1 == last and s * want == 0):
            return None
    if pat in MOTIVE:
        if m >= 2 and not x[2] > x[0]:
            return None                                       # 2파가 1파 시작을 넘음
        if m >= 3 and not x[3] > x[1] and last != 3:
            return None                                       # 3파가 1파 끝을 못 넘음
        if pat == 'imp':
            if m >= 4 and not x[4] > x[1]:
                return None                                   # 4파 1파 영역 침범
        else:
            if m >= 4 and not x[4] > x[2]:
                return None
        if m >= 5 and last != 5:
            if not x[5] > x[3]:
                return None                                   # 5파가 3파 끝을 못 넘음
            L1, L3, L5 = seg[0], seg[2], seg[4]
            if L3 < L1 and L3 < L5:
                return None                                   # 3파 최단
            if pat == 'diag':
                con = L3 < L1 and L5 < L3 and -seg[3] < -seg[1]
                exp = L3 > L1 and L5 > L3 and -seg[3] > -seg[1]
                if not (con or exp) or x[4] > x[1]:
                    return None                               # 대각 = 쐐기(1파 영역 겹침)
        if m >= 2 and 0.382 <= -seg[1] / seg[0] <= 0.786:
            b += FIB_B
        if m >= 4 and m != last and seg[2] > 0 and 0.236 <= -seg[3] / seg[2] <= 0.5:
            b += FIB_B
        if m >= 3 and last != 3 and seg[2] >= 1.618 * seg[0]:
            b += FIB_B
    elif pat == 'zz':
        if m >= 2 and not x[2] > x[0]:
            return None                                       # B 가 A 시작을 넘음
        if m >= 3 and last != 3 and not x[3] > x[1]:
            return None                                       # C 가 A 끝을 못 넘음
        if m >= 2 and 0.382 <= -seg[1] / seg[0] <= 0.786:
            b += FIB_B
        if m >= 3 and last != 3 and 0.618 <= seg[2] / seg[0] <= 1.618:
            b += FIB_B
    elif pat == 'flat':
        if m >= 2:
            r = -seg[1] / seg[0]
            if r > 1.618 or (last != 2 and r < 0.9):
                return None                                   # B = A 의 90~161.8%
        if m >= 3 and last != 3 and x[3] < x[1] - 0.1 * seg[0]:
            return None                                       # C 는 A 끝 근처까지
    elif pat == 'tri':
        a = [abs(s) for s in seg]
        con = all(a[i + 2] < a[i] for i in range(m - 2) if i + 2 != last)
        exp = all(a[i + 2] > a[i] for i in range(m - 2) if i + 2 != last)
        if m >= 3 and not (con or exp):
            return None
    elif pat in ('wxy', 'wxyxz', 'dzz'):
        for i in range(2, m + 1, 2):
            if not x[i] > x[0]:
                return None                                   # X 가 W 시작을 넘음
        if m == len(PAT[pat][1]) and last != m and not x[m] > x[1] - 0.1 * seg[0]:
            return None
    return b


class _Parser:
    def __init__(self, H, L, levels, th, pins=None, piv=None, depth=EXT_DEPTH):
        self.H, self.L, self.n = H, L, len(H)
        self.LH = [math.log(v) for v in H]
        self.LL = [math.log(v) for v in L]
        self.rm = _RM(H, L)
        self.lv = levels
        pv = piv if piv is not None else pivots(H, L, th)
        self.ph = [i for i, t in pv if t == 1]
        self.pl = [i for i, t in pv if t == -1]
        self.memo = {}
        self.depth = depth
        self.allow_relax = True
        self.pins = pins or {}           # 등급 → (경계 강제 봉 집합, 경계 금지 봉 집합)

    def px(self, i, d):
        return self.LH[i] if d > 0 else self.LL[i]

    def fav(self, s, e, d):
        """s~e 사이 방향 d 로 가장 나간 값(로그)"""
        return math.log(self.rm.hi(s, e)) if d > 0 else math.log(self.rm.lo(s, e))

    def _cands(self, pos, e, d, lo, hi):
        """pos 에서 방향 d 로 가는 파동이 끝날 수 있는 꼭지 q (pos+lo ≤ q ≤ pos+hi, q < e, 끝 = 구간 극점)"""
        arr = self.ph if d > 0 else self.pl
        i = bisect.bisect_left(arr, pos + max(1, lo))
        out = []
        while i < len(arr) and arr[i] <= min(pos + hi, e - 1):
            q = arr[i]
            if d > 0:
                if self.H[q] >= self.rm.hi(pos + 1, q) and self.H[q] > self.L[pos]:
                    out.append(q)
            else:
                if self.L[q] <= self.rm.lo(pos + 1, q) and self.L[q] < self.H[pos]:
                    out.append(q)
            i += 1
        return out

    def _start_ok(self, s, e, d, live):
        """충격 파동: 시작 = 구간의 반대 극점(진행 중이면 지금까지)"""
        e1 = max(s, e - 1) if not live else e
        return (self.L[s] <= self.rm.lo(s, e1)) if d > 0 else (self.H[s] >= self.rm.hi(s, e1))

    def _npiv(self, s, e):
        """s~e 안쪽 꼭지 수"""
        return (bisect.bisect_left(self.ph, e) - bisect.bisect_right(self.ph, s)) + (bisect.bisect_left(self.pl, e) - bisect.bisect_right(self.pl, s))

    def _pin_bad(self, deg, s, e):
        f, ban = self.pins.get(deg, ((), ()))
        for b in f:
            if s < b < e:
                return True
        return e in ban

    def leaf(self, s, e, d, live):
        """가장 작은 등급 한 파동: 안의 역방향 움직임이 클수록 감점"""
        if d > 0:
            mv = self.rm.hi(s, e) - self.L[s]
            if mv <= 0:
                return None
            pk, cm = self.H[s], 0.0
            for t in range(s + 1, e + 1):
                pk = max(pk, self.H[t]); cm = max(cm, pk - self.L[t])
        else:
            mv = self.H[s] - self.rm.lo(s, e)
            if mv <= 0:
                return None
            tr, cm = self.L[s], 0.0
            for t in range(s + 1, e + 1):
                tr = min(tr, self.L[t]); cm = max(cm, self.H[t] - tr)
        if live:
            # 진행 중: 지금 되돌림은 아직 다음 파동으로 인정 안 된 부분 — 극점 이후는 빼고 셈
            ex = self.rm.hi(s, e) if d > 0 else self.rm.lo(s, e)
            t2 = next(t for t in range(s, e + 1) if (self.H[t] if d > 0 else self.L[t]) == ex)
            return self.leaf(s, t2, d, False) if t2 > s else 0.0
        return -LEAF_K * cm / mv

    def wave(self, li, s, e, d, kind, live, ext=False, relax='auto'):
        """등급 li 의 한 파동(봉 s~e, 방향 d) 최선 해석 → (점수, 노드) 또는 None.
        규칙을 지키는 해석이 없으면(그때만) 가장 덜 어기는 해석(relax)"""
        if relax == 'auto':
            r = self.wave(li, s, e, d, kind, live, ext, False)
            if r is not None or not self.allow_relax:
                return r
            r = self.wave(li, s, e, d, kind, live, ext, True)
            if r is None and not ext and li < len(self.lv) - 1:
                sc = self.leaf(s, e, d, live)                 # 끝내 못 나눔 = 하위 미분할(dup)
                if sc is not None:
                    need = 2 if kind in ('cor', 'zzk', 'zz0') else 4       # 안 꼭지가 모자라면(일 종가로 안 보임) 가벼운 감점, 있는데 못 나누면 큰 감점
                    pen = UNDIV_PEN if self._npiv(s, e) >= need else UNDIV_FEW
                    r = (sc - pen, {'li': li, 's': s, 'e': e, 'd': d, 'live': live, 'kids': [], 'long': 1})
            return r
        key = (li, s, e, d, kind, live, ext, relax)
        if key in self.memo:
            return self.memo[key]
        self.memo[key] = None
        deg, lo, hi = self.lv[li]
        dur = e - s
        res = None
        if kind in ('imp', 'impD') and not self._start_ok(s, e, d, live):
            return None
        if not live and not ext:
            endx = self.px(e, d) * d
            if not endx > self.px(s, -d) * d:
                return None
        leafy = li == len(self.lv) - 1
        if not ext and dur > hi and (not live or dur > hi):
            # 기간 상한 초과 = 연장(같은 등급 마디)
            if dur <= hi * EXT_MAX ** self.depth:
                r = self.wave(li, s, e, d, kind, live, 1, relax)
                if r:
                    res = (r[0] - EXT_PEN, r[1])
            if res is None and leafy:                        # 진행 중이면 = 연장 진행 중(다음 파동이 확인되면 다시 해석)
                sc = self.leaf(s, e, d, live)
                if sc is not None:
                    res = (sc - (LONG_PEN if self._npiv(s, e) else LONG_FEW) * dur / hi, {'li': li, 's': s, 'e': e, 'd': d, 'live': live, 'kids': [], 'long': 1})
            if res is not None or leafy or relax is not True:   # 규칙 완화 단계에서도 연장이 안 될 때만(마지막 수단)
                self.memo[key] = res
                return res
            over = OVER_PEN * dur / hi                       # 연장으로도 못 나눔(같은 등급 크기 조정이 없음, 예: 1~2일 눌림뿐) → 한 단계 아래 등급으로 그대로 셈(감점)
        else:
            over = 0.0
        if leafy and not ext:
            sc = self.leaf(s, e, d, live)
            res = None if sc is None else (sc, {'li': li, 's': s, 'e': e, 'd': d, 'live': live, 'kids': []})
            self.memo[key] = res
            return res
        cli = li if ext else li + 1
        cdeg, clo, chi = self.lv[cli]
        best = None
        for pat in KIND[kind]:
            kinds, keys, pen = PAT[pat]
            for r in self._parts(cli, s, e, d, pat, kinds, live, ext, relax):
                sc = r[0] - pen - over
                if best is None or sc > best[0]:
                    best = (sc, {'li': li, 's': s, 'e': e, 'd': d, 'live': live, 'pat': pat, 'ext': ext, 'over': int(over > 0),
                                 'kids': [(keys[i], k) for i, k in enumerate(r[1])], 'viol': int(r[0] < -RELAX_PEN / 2 and relax)})
        self.memo[key] = best
        return best

    def _child(self, cli, a, b, di, kind, live, ext_parent):
        deg, lo, hi = self.lv[cli]
        dur = b - a
        if self._pin_bad(deg, a, b) if not live else self._pin_bad(deg, a, b + 1):
            return None
        if ext_parent and dur > hi:
            if ext_parent < self.depth and dur <= hi * EXT_MAX ** (self.depth - ext_parent):
                r = self.wave(cli, a, b, di, kind, live, ext_parent + 1)
                if r is not None:
                    return (r[0] - EXT_PEN, r[1])
            if cli == len(self.lv) - 1:
                sc = self.leaf(a, b, di, live)
                return None if sc is None else (sc - (LONG_PEN if self._npiv(a, b) else LONG_FEW) * dur / hi, {'li': cli, 's': a, 'e': b, 'd': di, 'live': live, 'kids': [], 'long': 1})
            return None
        r = self.wave(cli, a, b, di, kind, live)
        if r is None:
            return None
        sc = r[0]
        if dur < lo and not live:
            if dur < lo * MIN_TOL:
                return None                                   # 등급 기간 하한(사용자 12/13 '무조건') — 60% 미만은 이 등급 아님
            sc -= DUR_K * (lo - dur) / lo
        return (sc, r[1])

    def _parts(self, cli, s, e, d, pat, kinds, live, ext, relax=False):
        """패턴 하위 나누기 후보들(점수, [하위 노드]) — 진행 중이면 앞 몇 개만(마지막 = 진행 중)"""
        deg, lo, hi = self.lv[cli]
        k = len(kinds)
        hmax = hi * EXT_MAX ** (self.depth - (ext or 0))
        out = []
        x0 = self.px(s, -d) * d
        best = [None]

        def rec(i, pos, xs, sc, kids):
            di = d if i % 2 == 0 else -d
            # 마지막(완료) 또는 진행 중 마지막
            if live and e - pos >= 1 and self._start_ok(pos, e, di, True) and self._confirm(cli, pos, e, di, kids):
                xv = self.fav(pos, e, di) * d                 # 진행 중 하위 = 지금까지 가장 나간 값
                b = _rules(pat, xs + [xv], True, relax)
                if b is not None:
                    c = self._child(cli, pos, e, di, kinds[i], True, ext)
                    if c:
                        tot = sc + b + c[0]
                        if best[0] is None or tot > best[0][0]:
                            best[0] = (tot, kids + [c[1]])
            if i == k - 1:
                if not live:
                    xv = self.px(e, di) * d
                    b = _rules(pat, xs + [xv], False, relax)
                    if b is not None:
                        c = self._child(cli, pos, e, di, kinds[i], False, ext)
                        if c:
                            tot = sc + b + c[0]
                            if best[0] is None or tot > best[0][0]:
                                best[0] = (tot, kids + [c[1]])
                return
            for q in self._cands(pos, e, di, 1, hmax):
                xv = self.px(q, di) * d
                b = _rules(pat, xs + [xv], False, relax)
                if b is None:
                    continue
                c = self._child(cli, pos, q, di, kinds[i], False, ext)
                if c is None:
                    continue
                rec(i + 1, q, xs + [xv], sc + c[0], kids + [c[1]])

        rec(0, s, [x0], 0.0, [])
        if best[0]:
            out.append(best[0])
        return out

    def _confirm(self, cli, pos, e, di, kids):
        """진행 중 새 하위 파동 인정(사용자 12/13): 첫 하위면 그대로, 아니면 앞 하위를 23.6% 이상 되돌렸거나
        그 등급 기간 하한을 채움 — 아니면 앞 하위가 아직 진행 중(연장 여부는 다음 진행에서)"""
        if not kids:
            return True
        deg, lo, hi = self.lv[cli]
        p = kids[-1]
        size = abs(self.px(p['e'], p['d']) - self.px(p['s'], -p['d']))
        mv = abs(self.fav(pos, e, di) - self.px(pos, -di))
        return (size > 0 and mv >= CONFIRM * size) or (e - pos) >= max(lo, 2)


# ---------- 결과 행 ----------
def _rows(node, T, lv, key, out, extkey=None):
    """노드 → 등급별 행 [끝날짜, 표기, 진행중, 시작날짜, 고점끝, dup, 연장표기]"""
    deg = lv[node['li']][0]
    if node.get('ext'):
        for k2, ch in node['kids']:
            _rows(ch, T, lv, k2, out, (extkey + '|' + key) if extkey else key)
        return
    r = [T[node['e']][1 if node['d'] > 0 else 0], sym(deg, key), int(node['live']),
         T[node['s']][0 if node['d'] > 0 else 1], int(node['d'] > 0), 1 if node.get('long') else 0]
    if extkey:
        r.append('-'.join(sym(deg, k) for k in extkey.split('|')))
    out.setdefault(deg, []).append(r)
    for k2, ch in node['kids']:
        _rows(ch, T, lv, k2, out)


def _kind_of(key, pat):
    kinds, keys, _ = PAT[pat]
    return kinds[keys.index(key)]


# ---------- 사이클(주봉 장기) ----------
def _cycle_legs(H, L):
    """주봉 장기 흐름 → 사이클 다리(1~10년): 문턱을 올리며 끝난 다리가 모두 약 1년(40주) 이상이 되는 가장 작은 문턱,
    그래도 10년(520주)을 넘는 다리는 그 안을 더 작은 문턱으로 나눔(가장 큰 되돌림부터)"""
    lo_w, hi_w = 40, W_LEVELS[0][2]
    best = None
    for k in range(10, 95, 5):
        pv = pivots(H, L, k / 100)
        if len(pv) < 2:
            break
        best = pv
        if all(b[0] - a[0] >= lo_w for a, b in zip(pv[:-1], pv[1:-1])):
            break
    pv = list(best or [])
    rm = _RM(H, L)
    for _ in range(20):
        long_ = [(j, pv[j + 1][0] - pv[j][0]) for j in range(len(pv) - 1) if pv[j + 1][0] - pv[j][0] > hi_w]
        if not long_:
            break
        j = long_[0][0]
        (a, ta), (b, tb) = pv[j], pv[j + 1]
        # 그 다리 안에서 가장 큰 역방향 움직임(되돌림) 한 쌍을 꼭지로 넣음(양쪽 다리 40주 이상)
        bestc = None
        for p in range(a + lo_w, b - lo_w):
            # 상승 다리: 고점 p(그때까지 최고) → 저점 q(p 뒤 최저), 하락 다리는 반대 — q 는 p 뒤 lo_w 주 이상, 끝 b 앞 lo_w 주 이상
            if tb == 1 and H[p] < rm.hi(a, p) or tb != 1 and L[p] > rm.lo(a, p):
                continue
            q0, q1 = p + lo_w, min(b - lo_w, p + hi_w) - 1
            if q0 > q1:
                continue
            if tb == 1:
                v = rm.lo(q0, q1)
                if v > rm.lo(p, q0):
                    continue                      # p~q 사이에 더 낮은 곳이 있으면 q 가 극점 아님
                q = next(i for i in range(q0, q1 + 1) if L[i] == v)
                dd = math.log(H[p]) - math.log(L[q])
            else:
                v = rm.hi(q0, q1)
                if v < rm.hi(p, q0):
                    continue
                q = next(i for i in range(q0, q1 + 1) if H[i] == v)
                dd = math.log(H[q]) - math.log(L[p])
            if bestc is None or dd > bestc[0]:
                bestc = (dd, p, q)
        if bestc is None:
            break
        _, p, q = bestc
        pv[j + 1:j + 1] = [(p, tb), (q, -tb)]
    return pv


_SEQ = ['1', '2', '3', '4', '5', 'A', 'B', 'C']


def _label_seq(xs, up0):
    """사이클 다리 끝 가격(로그) xs[0..m] → 표기 순서(1~5 → A·B·C 반복) 중 3대 규칙을 가장 잘 지키는 것"""
    m = len(xs) - 1
    best = None
    for off in range(8):
        keys = [_SEQ[(off + i) % 8] for i in range(m)]
        # 방향: 1·3·5·B = 상승(장기 상승 가정), 2·4·A·C = 하락
        upk = lambda kk: kk in '135B'
        if upk(keys[0]) != up0:
            continue
        sc = 0.0
        for i, kk in enumerate(keys):
            if kk == '5' and i >= 4:
                xx = xs[i - 4:i + 2]
                if _rules('imp', xx, False) is None:
                    sc -= 2
                else:
                    sc += 1
            if kk == 'B' and i >= 1 and abs(xs[i + 1] - xs[i]) > 1.618 * abs(xs[i] - xs[i - 1]):
                sc -= 2                                       # B 가 A 의 161.8% 초과(플랫 상한·지그재그 A 시작 넘음)
            if kk == 'C' and i >= 2:
                xx = [-v for v in xs[i - 2:i + 2]]
                if _rules('zz', xx, False) is None and _rules('flat', xx, False) is None:
                    sc -= 1
        sc -= 0.3 * (keys[0] not in '1A')
        sc -= 0.6 * sum(1 for kk in keys if kk == 'B')       # 주식 장기 추세 = 상승: 상승 다리는 충격(1·3·5) 우선
        sc -= 0.6 * (keys[-1] == 'B')
        if best is None or sc > best[0]:
            best = (sc, keys)
    return best[1] if best else ['1'] * m


def _seg_legs(H, L, pv, lo, hi):
    """꼭지 pv 중 일부를 골라 다리(한 등급 파동 후보)로 나눔: 각 다리 lo~hi 봉, 끝 = 구간 극점, 안 역방향 움직임 작게(1차원 최적화)"""
    m = len(pv)
    if m < 2:
        return pv
    rm = _RM(H, L)
    best = [None] * m
    best[0] = (0.0, -1)
    for j in range(1, m):
        bj, tj = pv[j]
        for i in range(j - 1, -1, -1):
            bi, ti = pv[i]
            if bj - bi > hi * 3:
                break
            if ti == tj or best[i] is None:
                continue
            if tj == 1:
                if H[bj] < rm.hi(bi + 1, bj) or L[bi] > rm.lo(bi, bj - 1):
                    continue
                mv = H[bj] - L[bi]
                pk, cm = H[bi], 0.0
                for t in range(bi, bj + 1):
                    pk = max(pk, H[t]); cm = max(cm, pk - L[t])
            else:
                if L[bj] > rm.lo(bi + 1, bj) or H[bi] < rm.hi(bi, bj - 1):
                    continue
                mv = H[bi] - L[bj]
                tr, cm = L[bi], 0.0
                for t in range(bi, bj + 1):
                    tr = min(tr, L[t]); cm = max(cm, H[t] - tr)
            if mv <= 0:
                continue
            dur = bj - bi
            pen = 2.0 * cm / mv + (DUR_K * (lo - dur) / lo if dur < lo else 0) + (0.15 * (dur - hi) if dur > hi else 0)
            sc = best[i][0] - pen + 0.3                       # 다리 하나 = 작은 가점(너무 뭉치지 않게)
            if best[j] is None or sc > best[j][0]:
                best[j] = (sc, i)
    # 끝(마지막 꼭지 = 진행 중 극점)에서 거꾸로
    j = m - 1
    while best[j] is None and j > 0:
        j -= 1
    out = []
    while j >= 0:
        out.append(pv[j])
        j = best[j][1]
    return out[::-1]


def weekly_state(src):
    """장기 일봉 → 주봉 사이클·프라이머리(주봉 날짜 = 주중 최고·최저 종가일). JSON 으로 저장 가능한 값만"""
    W = weekly(src)
    st = {'v': 2, 'cyc': [], 'prim': [], 'dc': [[b['time'], b['close']] for b in src[-DC_N:]]}
    if len(W) < 60:
        return st
    H, L = [w['hc'] for w in W], [w['lc'] for w in W]
    T = [(w['lcd'], w['hcd']) for w in W]
    legs = _cycle_legs(H, L)
    if len(legs) < 2:
        return st
    n = len(W)
    # 진행 중 마지막 다리(사용자 12/13 — 진행을 보며 앞 파동 연장 여부 결정): 마지막 꼭지 뒤 움직임이 1년 미만이고
    # 앞 다리를 38.2% 넘게 되돌리지 않았으면 아직 새 사이클 파동이 아님 → 앞 다리가 오늘까지 진행 중(지금은 되돌림 중)
    pk, tk = legs[-1]
    if pk < n - 1:
        ok = True
        if len(legs) >= 2:
            pa = math.log(H[legs[-2][0]] if legs[-2][1] == 1 else L[legs[-2][0]])
            pb = math.log(H[pk] if tk == 1 else L[pk])
            fav = math.log(min(L[pk:]) if tk == 1 else max(H[pk:]))
            ok = (n - 1 - pk) >= W_LEVELS[0][1] or abs(fav - pb) >= 0.382 * abs(pb - pa)
        legs = legs + [(n - 1, -tk)] if ok else legs[:-1] + [(n - 1, tk)]
    xs = [math.log(H[i] if t == 1 else L[i]) for i, t in legs]
    keys = _label_seq(xs, legs[1][1] == 1)
    wth = WK_PIV * statistics.median([abs(W[i + 1]['close'] / W[i]['close'] - 1) for i in range(n - 1)] or [0.02])
    pv = pivots(H, L, max(wth, 0.005))
    keep = {i for i, _ in legs}
    sl = _seg_legs(H, L, pv, W_LEVELS[1][1], W_LEVELS[1][2])
    pv2 = sorted({(i, t) for i, t in sl} | {(i, t) for i, t in legs if 0 <= i < n})
    P = _Parser(H, L, W_LEVELS, 0, piv=pv2)   # 프라이머리 다리 경계만 꼭지로
    P2 = None
    for j, ((a, ta), (b, tb)) in enumerate(zip(legs, legs[1:])):
        live = j == len(legs) - 2
        d = 1 if tb == 1 else -1
        kk = keys[j]
        kind = 'impD' if kk in '15C' else 'imp' if kk == '3' else 'corT' if kk in '4B' else 'cor' if kk == '2' else 'any'
        r = None
        for kd in (kind,):          # 종류 고정(충격 자리는 충격·대각만) — 못 세면 규칙 완화·미분할로
            if r is None:
                r = P.wave(0, a, b, d, kd, live)
        if r is None or r[1].get('long'):
            # 프라이머리 다리 최적화(_seg_legs)가 긴 구간을 다리 하나로 뭉치면 안에 경계가 없어 사이클 파동을 못 나눔
            # (휴림로봇 2026-01~11 사이클 II 10개월 = 하위 파동 전무, 12/17) → 그 구간만 주봉 꼭지 전부로 다시 셈
            if P2 is None:
                P2 = _Parser(H, L, W_LEVELS, 0, piv=sorted(set(pv) | {(i, t) for i, t in legs if 0 <= i < n}))
            r2 = P2.wave(0, a, b, d, kind, live)
            if r2 is not None and (r is None or not r2[1].get('long')):
                r = r2
        node = r[1] if r else {'li': 0, 's': a, 'e': b, 'd': d, 'live': live, 'kids': [], 'long': 1}
        out = {}
        _rows(node, T, W_LEVELS, kk, out)
        st['cyc'] += out.get('사이클', [])
        # 프라이머리: 종류(일봉 다시 셀 때 씀) 붙여 저장
        prim = []
        _prim_nodes(node, kk, prim)
        if not prim:
            # 사이클 파동을 프라이머리로 끝내 못 나눔 → 프라이머리 행은 없이(virt) 일봉 인터미디에이트·마이너만 그 구간 안을 셈
            # (안 그러면 그 기간 전체가 하위 파동 전무 — 12/17)
            prim = [(kk, node, kind, None)]
            virt = True
        else:
            virt = False
        for pk, pnode, kd, extk in prim:
            row = [T[pnode['e']][1 if pnode['d'] > 0 else 0], sym('프라이머리', pk), int(pnode['live']),
                   T[pnode['s']][0 if pnode['d'] > 0 else 1], int(pnode['d'] > 0), 1 if pnode.get('long') else 0]
            if extk:
                row.append('-'.join(sym('프라이머리', k) for k in extk.split('|')))
            st['prim'].append({'r': row, 'kind': kd, 'virt': 1} if virt else {'r': row, 'kind': kd})
    return st


def _prim_nodes(cnode, ckey, out):
    """사이클 노드 → 프라이머리 노드들 [(표기, 노드, 종류, 연장표기)]"""
    if not cnode['kids']:
        return
    if cnode.get('ext'):
        for k2, ch in cnode['kids']:
            _prim_nodes(ch, k2, out)
        return
    def walk(node, key, kind, path):
        if node.get('ext'):
            for k2, g in node['kids']:
                walk(g, k2, _kind_of(k2, node['pat']), (path + '|' + key) if path else key)
        else:
            out.append((key, node, kind, path))
    for k, ch in cnode['kids']:
        walk(ch, k, _kind_of(k, cnode['pat']), None)


def state_dump(s):
    return s


def state_load(j):
    return j


def analyze(daily, long_daily=None, pins=None):
    return analyze_rest(daily, weekly_state(long_daily or daily), pins)


def analyze_rest(daily, ws, pins=None, _pm=0):
    """daily = 화면용 일봉(약 2년), ws = weekly_state. 반환 ew = {'lv': [[등급, [[끝, 표기, 진행중, 시작, 고점끝, dup(, 연장표기)]...]]...],
    'cur': [[등급, 표기, 시작]...], ('pin')}. 마이너·인터미디에이트 = 일봉으로 각 프라이머리 안을 다시 셈."""
    res = {'사이클': [list(r) for r in ws.get('cyc', [])], '프라이머리': [], '인터미디에이트': [], '마이너': []}
    daily = list(daily or [])
    w0 = len(daily)
    if daily and ws.get('dc'):
        pre = [{'time': t, 'close': c} for t, c in ws['dc'] if t < daily[0]['time']]
        daily = pre + daily                                  # 창 앞 일 종가(그 앞에서 시작한 프라이머리를 시작부터 세려고)
    n = len(daily)
    tix = {b['time']: i for i, b in enumerate(daily)}
    dates = [b['time'] for b in daily]

    def near(dt_):
        if dt_ in tix:
            return tix[dt_]
        i = bisect.bisect_left(dates, dt_)
        return i if i < n else None

    pz = {}
    for g, d_, lab, up in (pins or []):
        b = tix.get(d_)
        if b is None:
            continue
        f, ban = pz.setdefault(g, (set(), set()))
        (ban if lab == '-' else f).add(b)
    if n >= 30:
        C = [b['close'] for b in daily]
        th = 0.5 * statistics.median([abs(C[i + 1] / C[i] - 1) for i in range(n - 1)] or [0.01])
        P = _Parser(C, C, D_LEVELS, max(th, 0.002), pz, depth=1)   # 일봉 등급은 연장 한 단계(M3-1)까지
        T = [(t, t) for t in dates]
    prims = ws.get('prim', [])
    for p in prims:
        r, kind, virt = list(p['r']), p['kind'], p.get('virt')
        if not virt:                       # virt = 사이클을 못 나눈 자리: 프라이머리 행 없이 아래 등급만 셈
            res['프라이머리'].append(r)
        if n < 30 or r[3] < dates[0]:
            continue
        s = near(r[3])
        e = n - 1 if r[2] else near(r[0])
        if s is None or e is None or e <= s:
            continue
        d = 1 if r[4] else -1
        # 경계 = 그 근처 일 종가 극점(주봉 날짜 = 주중 극점일이라 대개 그대로)
        rr = None
        for kd in (kind,):          # 종류 고정(충격 자리는 충격·대각만) — 못 세면 규칙 완화·미분할로
            if rr is None:
                rr = P.wave(0, s, e, d, kd, bool(r[2]))
        if rr is None:
            if not virt:
                r[5] = 1
                res['프라이머리'][-1] = r
            continue
        out = {}
        node = rr[1]
        def down(nd):                     # 일봉으로 보니 프라이머리 기간 상한을 넘음(연장) → 같은 등급 마디는 주봉 해석을 따르고 하위만 씀
            if nd.get('ext'):
                for _, ch in nd['kids']:
                    down(ch)
            else:
                for k2, ch in nd['kids']:
                    _rows(ch, T, D_LEVELS, k2, out)
        down(node)
        if node.get('ext') and not virt:  # 일봉으로 본 연장 마디를 프라이머리 행으로(주봉 한 다리 → 연장 표기)
            base = ((r[6] + '-') if len(r) > 6 else '') + r[1]
            pr = {}
            for k2, ch in node['kids']:
                _rows(ch, T, D_LEVELS, k2, pr)
            prow = [x for x in pr.get('프라이머리', []) if True]
            if prow:
                res['프라이머리'].pop()
                for x in prow:
                    x = x[:6] + [base + (('-' + x[6]) if len(x) > 6 else '')] if len(x) > 6 else x[:6] + [base]
                    res['프라이머리'].append(x)
        for g in ('인터미디에이트', '마이너'):
            res[g] += out.get(g, [])
    lv = [[g, sorted(res[g], key=lambda x: (x[3], x[0]))] for g in ORDER if res.get(g)]
    cur = []
    for g, rows in lv:
        if rows and rows[-1][2]:
            x = rows[-1]
            cur.append([g, (x[6] + '-' + x[1]) if len(x) > 6 else x[1], x[3]])
    ew = {'lv': lv, 'cur': cur}
    if pins:
        st = []
        dl = dict((g, rows) for g, rows in lv)
        for g, d_, lab, up in pins:
            rows = [x for x in dl.get(g, []) if x[0] == d_ and not x[2]]
            if lab == '-':
                st.append([g, d_, 0 if rows else 1])
            else:
                st.append([g, d_, 1 if any(x[1] == lab for x in rows) or (lab == '' and rows) else 2 if rows else 0])
        ew['pin'] = st
    return ew
