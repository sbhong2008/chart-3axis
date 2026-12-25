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
DAY_EXT = 1             # 일봉 등급 연장 단계
CONFIRM = 0.236         # 진행 중 새 파동 인정: 앞 파동 23.6% 되돌림(또는 기간 하한 충족)
LEAF_K = 1.0            # 가장 작은 등급 한 파동 안 역방향 움직임 감점(크면 그 자리가 파동 경계여야 함)
CORR_TOL = 0.2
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

# 제1원칙(사용자 12/24, 불가침): 상승파 = 숫자이고 고점 = 5, 하락파 = 문자이고 저점 = C, 5 다음 조정은 반드시 A.
# → 파동의 종류는 자리가 아니라 방향이 정함: 상승 파동 안 = 항상 1·2·3·4·5, 하락 파동 안 = 항상 A·B·C(길면 C-A·C-B·C-C 로 연장).
#   W·X·Y·Z·D·E, 하락 안 1~5, 상승 안 A·B·C 는 문법에 없음. 안 맞으면 어기지 않고 미분할로 둠.
PAT = {
    'imp': (('up', 'dn', 'imp', 'dn', 'up'), '12345', 0.0),
    'diag': (('up', 'dn', 'up', 'dn', 'up'), '12345', 0.8),
    'zz': (('dn', 'up', 'dn'), 'ABC', 0.0),
}
KIND = {'up': ('imp', 'diag'), 'imp': ('imp',), 'dn': ('zz',)}


def _dir_kind(kind, d):
    return 'dn' if d < 0 else 'imp' if kind == 'imp' else 'up'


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
        return None


def _alt_ok(x, live):
    m = len(x) - 1
    for i in range(m):
        s = x[i + 1] - x[i]
        want = 1 if i % 2 == 0 else -1
        if s * want <= 0 and not (live and i + 1 == m and s == 0):
            return False
    return True


def _short3(x):
    """3파가 1·3·5 중 가장 짧은가 — 비율(로그)과 가격 차 둘 중 하나라도 그러면 금지(사용자 12/24 '무조건', 화면은 가격 눈금)"""
    for h in (x, [math.exp(v) for v in x]):
        a, b, c = h[1] - h[0], h[3] - h[2], h[5] - h[4]
        if b < a and b < c:
            return True
    return False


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
        if m >= 5 and _short3(x):
            return None                                       # 진행 중 5파가 이미 3파보다 긺 = 3파 최단(사용자 12/24 '무조건')
        if m >= 5 and last != 5:
            if not x[5] > x[3]:
                return None                                   # 5파가 3파 끝을 못 넘음
            L1, L3, L5 = seg[0], seg[2], seg[4]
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
    def __init__(self, H, L, levels, th, pins=None, piv=None, depth=EXT_DEPTH, req=None):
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
        self.req = req or {}             # 극점 원칙(사용자 12/20): 등급 → {봉: 'h'(최고점 = 5) | 'l'(최저점 = C·Y·Z 또는 C 안 5)}

    def _end_ok(self, deg, q, kk, lk, kind=None):
        t = self.req.get(deg, {}).get(q)
        return t is None or kk == ('5' if t in 'hH' else 'C')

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
        e1 = e
        return (self.L[s] <= self.rm.lo(s, e1)) if d > 0 else (self.H[s] >= self.rm.hi(s, e1))

    def _ends_ok(self, s, e, d, live):
        """제1원칙: 못 나눈 파동도 시작·끝 = 구간 극점(고점 = 5, 저점 = C 자리)"""
        if not self._start_ok(s, e, d, live):
            return False
        return live or (self.H[e] >= self.rm.hi(s, e) if d > 0 else self.L[e] <= self.rm.lo(s, e))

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

    def wave(self, li, s, e, d, kind, live, ext=False, relax='auto', lk=False):
        """등급 li 의 한 파동(봉 s~e, 방향 d) 최선 해석 → (점수, 노드) 또는 None.
        규칙을 지키는 해석이 없으면(그때만) 가장 덜 어기는 해석(relax)"""
        kind = _dir_kind(kind, d)
        if relax == 'auto':
            r = self.wave(li, s, e, d, kind, live, ext, False, lk)
            if r is not None or not self.allow_relax:
                return r
            r = self.wave(li, s, e, d, kind, live, ext, True, lk)
            if r is None and not ext and li < len(self.lv) - 1 and self._ends_ok(s, e, d, live):
                sc = self.leaf(s, e, d, live)                 # 끝내 못 나눔 = 하위 미분할(dup)
                if sc is not None:
                    need = 2 if d < 0 else 4       # 안 꼭지가 모자라면(일 종가로 안 보임) 가벼운 감점, 있는데 못 나누면 큰 감점
                    pen = UNDIV_PEN if self._npiv(s, e) >= need else UNDIV_FEW
                    r = (sc - pen, {'li': li, 's': s, 'e': e, 'd': d, 'live': live, 'kids': [], 'long': 1})
            return r
        key = (li, s, e, d, kind, live, ext, relax, lk)
        if key in self.memo:
            return self.memo[key]
        self.memo[key] = None
        deg, lo, hi = self.lv[li]
        dur = e - s
        res = None
        if not self._start_ok(s, e, d, live):
            return None
        if not live and not ext:
            endx = self.px(e, d) * d
            if not endx > self.px(s, -d) * d:
                return None
        if not live and (self.H[e] < self.rm.hi(s, e) if d > 0 else self.L[e] > self.rm.lo(s, e)):
            return None                                       # 제1원칙: 끝 = 구간 최고(5)·최저(C)
        leafy = li == len(self.lv) - 1
        if not ext and dur > hi and (not live or dur > hi):
            # 기간 상한 초과 = 연장(같은 등급 마디)
            if dur <= hi * EXT_MAX ** self.depth:
                r = self.wave(li, s, e, d, kind, live, 1, relax, lk)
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
            for r in self._parts(cli, s, e, d, pat, kinds, live, ext, relax, lk):
                sc = r[0] - pen - over
                if best is None or sc > best[0]:
                    best = (sc, {'li': li, 's': s, 'e': e, 'd': d, 'live': live, 'pat': pat, 'ext': ext, 'over': int(over > 0),
                                 'kids': [(keys[i], k) for i, k in enumerate(r[1])], 'viol': int(r[0] < -RELAX_PEN / 2 and relax)})
        self.memo[key] = best
        return best

    def _child(self, cli, a, b, di, kind, live, ext_parent, lk=False, corr=False):
        deg, lo, hi = self.lv[cli]
        dur = b - a
        if self._pin_bad(deg, a, b) if not live else self._pin_bad(deg, a, b + 1):
            return None
        if ext_parent and dur > hi:
            if ext_parent < self.depth and dur <= hi * EXT_MAX ** (self.depth - ext_parent):
                r = self.wave(cli, a, b, di, kind, live, ext_parent + 1, 'auto', lk)
                if r is not None:
                    return (r[0] - EXT_PEN, r[1])
            if cli == len(self.lv) - 1:
                if not self._ends_ok(a, b, di, live):
                    return None
                sc = self.leaf(a, b, di, live)
                return None if sc is None else (sc - (LONG_PEN if self._npiv(a, b) else LONG_FEW) * dur / hi, {'li': cli, 's': a, 'e': b, 'd': di, 'live': live, 'kids': [], 'long': 1})
            return None
        r = self.wave(cli, a, b, di, kind, live, False, 'auto', lk)
        if r is None:
            return None
        sc = r[0]
        if dur < lo and not live:
            if dur < lo * (CORR_TOL if corr else MIN_TOL):
                return None                                   # 등급 기간 하한(사용자 12/13 '무조건') — 60% 미만은 이 등급 아님
            sc -= DUR_K * (lo - dur) / lo
        return (sc, r[1])

    def _parts(self, cli, s, e, d, pat, kinds, live, ext, relax=False, lk=False):
        """패턴 하위 나누기 후보들(점수, [하위 노드]) — 진행 중이면 앞 몇 개만(마지막 = 진행 중)"""
        deg, lo, hi = self.lv[cli]
        k = len(kinds)
        hmax = hi * EXT_MAX ** (self.depth - (ext or 0))
        out = []
        x0 = self.px(s, -d) * d
        best = [None]
        keys = PAT[pat][1]

        rq = self.req.get(deg, {})

        def clk(i, a, q, di):
            """하위 i(a~q, 방향 di)의 극점 원칙 통과? → (통과, 그 하위의 lk). 극점이 진행 중 하위 안에 있어도(아직 되돌림 미확정) 같음.
            연장 마디 안은 위(연장 파동 표기)에서 이미 봄"""
            if ext:
                return True, lk
            kk = keys[i]
            for b_, t_ in rq.items():
                if a < b_ <= q:
                    if (t_ in 'hH') != (di > 0):
                        if b_ < q:
                            return False, False          # 하락 파동이 최고점을(상승이 최저점을) 안에 품음 = 확장 B 등 — 극점은 5·C 끝이어야 함
                    elif not self._end_ok(deg, b_, kk, lk, kinds[i]):
                        return False, False
            return True, kk in 'CYZ' or (kk == '5' and lk)

        def rec(i, pos, xs, sc, kids):
            di = d if i % 2 == 0 else -d
            # 마지막(완료) 또는 진행 중 마지막
            if live and e - pos >= 1 and self._start_ok(pos, e, di, True) and self._confirm(cli, pos, e, di, kids):
                xv = self.fav(pos, e, di) * d                 # 진행 중 하위 = 지금까지 가장 나간 값
                b = _rules(pat, xs + [xv], True, relax)
                ok_, lk_ = clk(i, pos, e, di)
                if b is not None and ok_:
                    c = self._child(cli, pos, e, di, kinds[i], True, ext, lk_, i % 2 == 1)
                    if c:
                        tot = sc + b + c[0]
                        if best[0] is None or tot > best[0][0]:
                            best[0] = (tot, kids + [c[1]])
            if i == k - 1:
                if not live:
                    xv = self.px(e, di) * d
                    b = _rules(pat, xs + [xv], False, relax)
                    ok_, lk_ = clk(i, pos, e, di)
                    if b is not None and ok_:
                        c = self._child(cli, pos, e, di, kinds[i], False, ext, lk_, i % 2 == 1)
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
                ok_, lk_ = clk(i, pos, q, di)
                if not ok_:
                    continue
                c = self._child(cli, pos, q, di, kinds[i], False, ext, lk_, i % 2 == 1)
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
        if pos in self.req.get(deg, {}):
            return True                      # 사상 최고·최저점(5·C 끝) 뒤 움직임 = 바로 다음 파동(사용자 12/20)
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
def _cycle_legs(H, L, rm=None):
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
    return _split_long(H, L, list(best or []), lo_w, hi_w, rm)


def _snap(H, L, legs):
    """꼭지마다 이웃 꼭지 사이의 진짜 극점으로(동률이면 나중 날) — 사이클 다리 끝이 사상 최고·최저 주를 비껴가지 않게(12/21)"""
    lg = list(legs)
    for _ in range(3):
        ch = False
        for k in range(len(lg) - 1):                       # 마지막 = 진행 중 끝(오늘) — 그대로
            a = lg[k - 1][0] + 1 if k > 0 else 0
            b = lg[k + 1][0] - 1
            if a > b:
                continue
            i = (min(range(a, b + 1), key=lambda t: (L[t], -t)) if lg[k][1] == -1 else max(range(a, b + 1), key=lambda t: (H[t], t)))
            if i != lg[k][0]:
                lg[k] = (i, lg[k][1]); ch = True
        if not ch:
            break
    return lg


def _split_long(H, L, pv, lo_w, hi_w, rm=None):
    """10년(hi_w)을 넘는 다리를 그 안 가장 큰 되돌림 한 쌍으로 나눔(양쪽 lo_w 이상). rm = 같은 H·L 로 미리 만든 표(재사용)"""
    rm = rm or _RM(H, L)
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
            # 넣는 두 꼭지가 진짜 극점이어야 함(12/21: KG파이낸셜 2019-08 저점 뒤 2020-03 사상 최저가 B 상승 안에 묻히던 것)
            if tb == 1 and (H[p] < rm.hi(p, q) or L[q] > rm.lo(q, b)) or tb != 1 and (L[p] > rm.lo(p, q) or H[q] < rm.hi(q, b)):
                continue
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


_UNITS = {   # 사이클 다리 문법(사용자 12/20): 상승 = 숫자(충격), 하락 = 문자(조정). (표기, 연장 가능)
    'imp': [('1', 1), ('2', 0), ('3', 1), ('4', 0), ('5', 1)],
    'abc': [('A', 1), ('B', 0), ('C', 1)],
}
_UPEN = {'imp': 0.0, 'abc': 0.0, 'wxy': 1.0, 'wxyxz': 2.0}


def _imp_bad(x):
    """상승 1~5 끝 가격(로그) → 3대 규칙 위반? (충격 또는 쐐기 대각이면 통과)"""
    return _rules('imp', x, False) is None and _rules('diag', x, False) is None


def _steps_ok(tk, xs, m):
    """제1원칙(사용자 12/24 '모든 파동에 동일, 예외 없음'): 한 묶음(1~5 또는 A~C) 안 꼭지는 추세 방향으로 계속 나아감
    (상승세 = 고점·저점 모두 높아짐 → 최고 5, 하락세 = 모두 낮아짐 → 최저 C). 자료 앞에서 잘린 묶음에도 적용. 진행 중 마지막 파동만 아직 못 넘은 상태 허용
    tk = [(표기, 시작 꼭지, 끝 꼭지)]"""
    q, grp = [], None
    for k, a, b in tk:
        g = 'n' if k in '12345' else 'l' if k in 'ABC' else None
        if g is None or g != grp or k in '1A' or q[-1] != a:
            q, grp = [a], g
        q.append(b)
        if g and len(q) >= 3 and b != m:
            d = 1 if g == 'n' else -1
            if d * (xs[q[-1]] - xs[q[-3]]) <= 0:
                return False
    return True


def _label_cyc(xs, up0, hi_i=None, lo_i=None):
    """사이클 다리 끝 가격(로그) xs[0..m] → [(표기, 연장표기)] (사용자 12/20 극점 원칙):
    숫자 = 상승 충격(1~5), 문자 = 하락 조정(A·B·C, W·X·Y(·X·Z)) — 충격 → 조정 → 충격 … 반복.
    3·5·1·A·C 는 같은 등급 5마디로 연장 가능(한 묶음에 하나). 꼭지 hi_i(사상 최고) = 5 끝, lo_i(사상 최저) = C·Y·Z 끝
    (진행 중 마지막 다리면 5 또는 5 연장 안, C·Y·Z 또는 그 연장 안). 맞는 표기가 없으면 None"""
    m = len(xs) - 1
    if any((xs[j + 1] - xs[j]) * (1 if (j % 2 == 0) == up0 else -1) <= 0 for j in range(m - 1)):
        return None                                       # 가격이 안 움직인 다리(거래정지)는 파동 아님
    best = [None]
    seqs = []

    def slots(unit):
        return _UNITS[unit]

    def dfs(j, unit, si, used_ext, out):
        if len(seqs) > 20000:
            return
        if j >= m:
            seqs.append(list(out))
            return
        sl = slots(unit)
        if si >= len(sl):
            nxt = ['abc'] if unit == 'imp' else ['imp']
            for u in nxt:
                dfs(j, u, 0, False, out)
            return
        key, exok = sl[si]
        upk = (unit == 'imp' and key in '135') or (unit == 'abc' and key == 'B') or (unit != 'imp' and key == 'X')
        upj = up0 if j % 2 == 0 else not up0
        if upk != upj:
            return
        out.append((key, '', unit))
        dfs(j + 1, unit, si + 1, used_ext, out)
        out.pop()
        if exok and not used_ext and j + 1 < m:          # 연장: 5마디(덜 끝난 연장 = 마지막 다리가 새 최고·최저일 때만)
            ek = '12345' if unit == 'imp' else 'ABC'      # 상승 연장 = 1~5, 하락 연장 = A·B·C
            k = min(len(ek), m - j)
            if k >= 2 and (k == len(ek) or (j + k == m and m in (hi_i, lo_i))):
                for t in range(k):
                    out.append((ek[t], key, unit))
                dfs(j + k, unit, si + 1, True, out)
                del out[-k:]

    for u in ('imp', 'abc'):
        for si in range(len(_UNITS[u])):
            dfs(0, u, si, False, [])

    def score(seq):
        sc = 0.0
        t0 = seq[0][1] or seq[0][0]
        if lo_i == 0 and not (t0 == '1' and seq[0][0] == '1') or hi_i == 0 and not (t0 == 'A' and seq[0][0] == 'A'):
            return None                                   # 첫 꼭지 = 사상 최저 → 새 1파부터, 사상 최고 → A·W 부터(12/21)
        if seq[0][1]:
            sc -= 1.0                                     # 연장 마디 한가운데서 시작(근거 없음)
        elif seq[0][0] not in '1A':
            sc -= 0.3
        # 꼭지 j(다리 j-1 끝) 표기
        for j, (k, pth, u) in enumerate(seq):
            top = pth or k
            endp = j + 1
            last = endp == m
            done = (not pth) or k in '5C'                  # 그 표기(연장이면 연장 전체)가 여기서 끝남
            if endp == hi_i:
                if top != '5' or not (done or last):
                    return None
            if endp == lo_i:
                if top != 'C' or not (done or last):
                    return None
            if pth:
                sc -= EXT_PEN / 5
                if k == '5' and j >= 4 and all(seq[j - 4 + t][1] == pth and seq[j - 4 + t][0] == str(t + 1) for t in range(5)):
                    sub = xs[j - 4:j + 2]                 # 연장 마디 다섯 = 충격 규칙
                    if u == 'imp' and _imp_bad(sub):
                        return None                       # 3대 규칙은 무조건(사용자 12/24)
                    sc += 1
            if not pth and k == 'B':
                sc -= 0.6
        # 묶음 단위 규칙 점수(연장 = 끝점만)
        tops = []                                         # (표기, 묶음, 끝 꼭지)
        for j, (k, pth, u) in enumerate(seq):
            if not pth:
                tops.append((k, u, j + 1))
            elif k in '5C':
                tops.append((pth, u, j + 1))
        def runs(tk):                                     # [(표기, 시작 꼭지, 끝 꼭지)] 에서 1~5 묶음마다 규칙 확인
            for i, (k, a, b) in enumerate(tk):
                if k != '1':
                    continue
                q = [xs[a], xs[b]]
                e_ = b
                for w, (k2, a2, b2) in zip('2345', tk[i + 1:]):
                    if k2 != w or a2 != e_:
                        break
                    q.append(xs[b2]); e_ = b2
                lv_ = e_ == m
                if _rules('imp', q, lv_) is None and _rules('diag', q, lv_) is None:
                    return False
            return True
        tk, sub_ = [], []
        for j, (k, pth, u) in enumerate(seq):
            if not pth:
                tk.append((k, j, j + 1)); sub_.append(('-', j, j + 1))
            else:
                if tk and tk[-1][0] == pth and tk[-1][2] == j and seq[j - 1][1] == pth:
                    tk[-1] = (pth, tk[-1][1], j + 1)
                else:
                    tk.append((pth, j, j + 1))
                sub_.append((k, j, j + 1))
        if not runs(tk) or not runs(sub_) or not _steps_ok(tk, xs, m) or not _steps_ok(sub_, xs, m):
            return None
        units_seen = []
        for i, (k, u, e) in enumerate(tops):
            if k == '5' and u == 'imp' and i >= 4 and [t[0] for t in tops[i - 4:i + 1]] == ['1', '2', '3', '4', '5']:
                st = tops[i - 5][2] if i >= 5 else 0
                if i == 4 and tops[0][0] == '1' and seq[0][0] in '1':
                    st = 0
                pts = [xs[st]] + [xs[t[2]] for t in tops[i - 4:i + 1]]
                if _imp_bad(pts):
                    return None
                sc += 1
            if k == 'B' and u == 'abc' and i >= 1 and tops[i - 1][0] == 'A':
                a0 = xs[tops[i - 2][2]] if i >= 2 else xs[0]
                if abs(xs[e] - xs[tops[i - 1][2]]) > 1.618 * abs(xs[tops[i - 1][2]] - a0):
                    sc -= 2
            if k == 'C' and u == 'abc' and i >= 2 and tops[i - 1][0] == 'B' and tops[i - 2][0] == 'A':
                a0 = xs[tops[i - 3][2]] if i >= 3 else xs[0]
                xx = [-v for v in [a0, xs[tops[i - 2][2]], xs[tops[i - 1][2]], xs[e]]]
                if _rules('zz', xx, False) is None and _rules('flat', xx, False) is None:
                    sc -= 1
            if k in ('Y', 'Z') and i >= 2:
                sc -= _UPEN[u] / (3 if u == 'wxy' else 5) * 0   # 묶음 감점은 아래에서 한 번
        for j, (k, pth, u) in enumerate(seq):
            if not pth and k in 'WXYZ':
                sc -= _UPEN[u] / len(_UNITS[u])
        return sc

    for q in seqs:
        v = score(q)
        if v is not None and (best[0] is None or v > best[0][0]):
            best[0] = (v, q)
    return [(k, pth) for k, pth, u in best[0][1]] if best[0] else None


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
        # 1년 남짓 안 된 종목(신규 상장 등) = 사이클·프라이머리 표기 없이, 프라이머리 크기 다리(virt)마다 일봉 인터·마이너만 셈
        # (안 그러면 화면 전체가 파동 전무 — 12/18 전 종목 재검증 노타 등 152종목)
        if len(W) >= 8:
            H, L = [w['hc'] for w in W], [w['lc'] for w in W]
            T = [(w['lcd'], w['hcd']) for w in W]
            n = len(W)
            wth = WK_PIV * statistics.median([abs(W[i + 1]['close'] / W[i]['close'] - 1) for i in range(n - 1)] or [0.02])
            sl = _seg_legs(H, L, pivots(H, L, max(wth, 0.005)), W_LEVELS[1][1], W_LEVELS[1][2])
            if sl and sl[-1][0] < n - 1:
                sl = sl + [(n - 1, -sl[-1][1])]
            for j, ((a, ta), (b, tb)) in enumerate(zip(sl, sl[1:])):
                up = tb == 1
                st['prim'].append({'r': [T[b][1 if up else 0], sym('프라이머리', '1'), int(j == len(sl) - 2),
                                         T[a][0 if up else 1], int(up), 0], 'kind': 'any', 'virt': 1})
        return st
    H, L = [w['hc'] for w in W], [w['lc'] for w in W]
    T = [(w['lcd'], w['hcd']) for w in W]
    rm = _RM(H, L)                        # 주봉 전체 표 하나를 아래에서 계속 재사용(12/25 속도 — 결과 같음)
    legs = _cycle_legs(H, L, rm)
    if len(legs) < 2:
        return st
    # 첫 꼭지 = 자료 시작 ~ 둘째 꼭지 사이 진짜 극점(지그재그 시작 치우침 — DB 2015-01 사상 최저가 첫 상승 다리 안에 묻히던 것)
    i1, t0 = legs[1][0], legs[0][1]
    i0 = (min(range(i1), key=lambda i: (L[i], -i)) if t0 == -1 else max(range(i1), key=lambda i: (H[i], i))) if i1 > 0 else legs[0][0]
    legs = [(i0, t0)] + legs[1:]
    n = len(W)
    # 진행 중 마지막 다리(사용자 12/13 — 진행을 보며 앞 파동 연장 여부 결정): 마지막 꼭지 뒤 움직임이 1년 미만이고
    # 앞 다리를 38.2% 넘게 되돌리지 않았으면 아직 새 사이클 파동이 아님 → 앞 다리가 오늘까지 진행 중(지금은 되돌림 중)
    pk, tk = legs[-1]
    ath, atl = max(range(n), key=lambda i: (H[i], i)), min(range(n), key=lambda i: (L[i], -i))
    if pk < n - 1:
        ok = True
        if len(legs) >= 2:
            pa = math.log(H[legs[-2][0]] if legs[-2][1] == 1 else L[legs[-2][0]])
            pb = math.log(H[pk] if tk == 1 else L[pk])
            fav = math.log(min(L[pk:]) if tk == 1 else max(H[pk:]))
            ok = (n - 1 - pk) >= W_LEVELS[0][1] or abs(fav - pb) >= 0.382 * abs(pb - pa) or pk in (ath, atl)
        legs = legs + [(n - 1, -tk)] if ok else legs[:-1] + [(n - 1, tk)]
        legs = _split_long(H, L, legs, 40, W_LEVELS[0][2], rm)   # 진행 중 마지막 다리도 10년 넘으면 나눔(12/20 깨끗한나라 2015~ 하락 11년)
    legs = _snap(H, L, legs)
    def _px(lg):
        """꼭지 가격(로그). 진행 중 마지막 다리 끝 = 최근 주가 아니라 지금까지의 극점(앞 파동들과 비교하는 값, 사용자 12/24)"""
        v = [math.log(H[i] if t == 1 else L[i]) for i, t in lg]
        if len(lg) > 1 and lg[-1][0] == n - 1:
            a_, t_ = lg[-2][0], lg[-1][1]
            v[-1] = math.log(max(H[a_ + 1:]) if t_ == 1 else min(L[a_ + 1:]))
        return v
    xs = _px(legs)
    # 극점 원칙(사용자 12/20): 사상 최고 종가 = 5 끝, 사상 최저 = C·Y·Z 끝(첫 꼭지면 시작이라 상관없음)
    lix = [i for i, _ in legs]
    hi_i = lix.index(ath) if ath in lix else None
    lo_i = lix.index(atl) if atl in lix else None
    m_ = len(legs) - 1                    # 극점이 진행 중 마지막 다리 안(되돌림 미확정) = 그 다리가 5·C 진행
    if hi_i is None and legs[-2][0] < ath and legs[-1][1] == 1:
        hi_i = m_
    if lo_i is None and legs[-2][0] < atl and legs[-1][1] == -1:
        lo_i = m_
    kp, st['xok'] = None, 0

    def _idx(lg):
        li_ = [i for i, _ in lg]
        h_ = li_.index(ath) if ath in li_ else (len(lg) - 1 if lg[-2][0] < ath and lg[-1][1] == 1 else None)
        l_ = li_.index(atl) if atl in li_ else (len(lg) - 1 if lg[-2][0] < atl and lg[-1][1] == -1 else None)
        return h_, l_
    kp = _label_cyc(xs, legs[1][1] == 1, hi_i, lo_i)
    if kp is None:
        # 다리 개수가 모자라 최고 = 5·최저 = C 를 함께 못 맞춤 → 한 다리 안 가장 큰 되돌림(양쪽 31주 이상)을 꼭지로 더해 다시(최대 2번)
      spl, lab = {}, {}                   # 같은 다리 나누기·같은 꼭지 묶음 표기는 한 번만 계산(12/25 속도 — 결과 같음)
      for lo31 in (int(W_LEVELS[0][1] * MIN_TOL), 20, 13, 8, 4, 2, 1):
        cand = [legs]
        for _ in range(4):
            nxt = []
            for lg in cand:
                ex = [k for k, (i, _) in enumerate(lg) if i in (ath, atl)] + [len(lg) - 1]
                for j in range(len(lg) - 1):
                    dj = lg[j + 1][0] - lg[j][0]
                    l2 = None
                    if dj > 2 * lo31:
                        ky = (lg[j], lg[j + 1], lo31)
                        if ky not in spl:
                            spl[ky] = _split_long(H, L, [lg[j], lg[j + 1]], lo31, dj - 1, rm)
                        l2 = lg[:j] + spl[ky] + lg[j + 2:]
                    if l2 and len(l2) > len(lg):
                        nxt.append((min(min(abs(j - k), abs(j + 1 - k)) for k in ex), len(nxt), l2))   # 극점 옆 다리부터
            nxt = [l2 for _, _, l2 in sorted(nxt)]
            got = []
            for lg in nxt:
                lg = _snap(H, L, lg)
                ky = tuple(lg)
                if ky not in lab:
                    h_, l_ = _idx(lg)
                    x2 = _px(lg)
                    lab[ky] = (x2, _label_cyc(x2, lg[1][1] == 1, h_, l_))
                x2, k2 = lab[ky]
                if k2 is not None:
                    got.append((len(lg), lg, x2, k2))
            if got:
                _, legs, xs, kp = min(got, key=lambda g: g[0])
                break
            cand = nxt[:16]
        if kp is not None:
            st['short'] = lo31
            break
    if kp is not None:
        st['xok'] = 1
    else:
        for lv_, (h_, l_) in ((2, (hi_i, None)), (3, (None, lo_i))):
            kp = _label_cyc(xs, legs[1][1] == 1, h_, l_)    # 그래도 안 되면 최고점 조건만 → 최저점 조건만 → 옛 방식
            if kp is not None:
                st['xok'] = lv_
                break
    if kp is None:
        kp = [(k, '') for k in _label_seq(xs, legs[1][1] == 1)]
        for i, (k, _) in enumerate(kp):
            q = [xs[i]] + [xs[j + 1] for j in range(i, min(i + 5, len(kp)))]
            if k == '1' and _rules('imp', q, i + 5 >= len(kp)) is None and _rules('diag', q, i + 5 >= len(kp)) is None:
                st['nocyc'] = 1                           # 제1원칙·3대 규칙을 함께 지키는 사이클 표기가 없음
    if not all(p_ for _, p_ in kp) and not any(p_ for _, p_ in kp) and not _steps_ok([(k, i, i + 1) for i, (k, _) in enumerate(kp)], xs, len(kp)):
        st['nocyc'] = 1
    keys = [k for k, _ in kp]
    # 아래 등급(프라이머리) 극점 원칙: 사상 최고·최저 종가 주
    wreq = {'프라이머리': {ath: 'h', atl: 'l'}}
    st['px'] = {T[i][0 if t == -1 else 1]: (L[i] if t == -1 else H[i]) for i, t in legs}
    st['ext'] = [W[ath]['hcd'], W[atl]['lcd']]   # 사상 최고·최저 종가일 — 일봉 등급(인터·마이너)도 같은 날에 5·C 로 끝나게
    wth = WK_PIV * statistics.median([abs(W[i + 1]['close'] / W[i]['close'] - 1) for i in range(n - 1)] or [0.02])
    pv = pivots(H, L, max(wth, 0.005))
    keep = {i for i, _ in legs}
    sl = _seg_legs(H, L, pv, W_LEVELS[1][1], W_LEVELS[1][2])
    pv2 = sorted({(i, t) for i, t in sl} | {(i, t) for i, t in legs if 0 <= i < n} | {(ath, 1), (atl, -1)})
    P = _Parser(H, L, W_LEVELS, 0, piv=pv2, req=wreq)   # 프라이머리 다리 경계만 꼭지로
    P2 = None
    for j, ((a, ta), (b, tb)) in enumerate(zip(legs, legs[1:])):
        live = j == len(legs) - 2
        d = 1 if tb == 1 else -1
        kk, xk = kp[j]
        kind = _dir_kind('imp' if kk == '3' else 'up', d)
        top = xk or kk
        lk0 = top in 'CYZ'
        r = None
        for kd in (kind,):          # 종류 고정(충격 자리는 충격·대각만) — 못 세면 규칙 완화·미분할로
            if r is None:
                r = P.wave(0, a, b, d, kd, live, False, 'auto', lk0)
        if r is None or r[1].get('long'):
            # 프라이머리 다리 최적화(_seg_legs)가 긴 구간을 다리 하나로 뭉치면 안에 경계가 없어 사이클 파동을 못 나눔
            # (휴림로봇 2026-01~11 사이클 II 10개월 = 하위 파동 전무, 12/17) → 그 구간만 주봉 꼭지 전부로 다시 셈
            if P2 is None:
                P2 = _Parser(H, L, W_LEVELS, 0, piv=sorted(set(pv) | {(i, t) for i, t in legs if 0 <= i < n}), req=wreq)
            r2 = P2.wave(0, a, b, d, kind, live, False, 'auto', lk0)
            if r2 is not None and (r is None or not r2[1].get('long')):
                r = r2
        node = r[1] if r else {'li': 0, 's': a, 'e': b, 'd': d, 'live': live, 'kids': [], 'long': 1}
        out = {}
        _rows(node, T, W_LEVELS, kk, out, xk or None)
        st['cyc'] += [] if st.get('nocyc') else out.get('사이클', [])
        # 프라이머리: 종류(일봉 다시 셀 때 씀) 붙여 저장
        prim = []
        _prim_nodes(node, kk, prim, kind)
        for pk, pnode, kd, extk in prim:
            virt = pnode['li'] == 0        # 사이클 파동(연장 마디 포함)을 프라이머리로 못 나눔 → 프라이머리 행 없이 일봉 인터·마이너만
            row = [T[pnode['e']][1 if pnode['d'] > 0 else 0], sym('프라이머리', pk), int(pnode['live']),
                   T[pnode['s']][0 if pnode['d'] > 0 else 1], int(pnode['d'] > 0), 1 if pnode.get('long') else 0]
            if extk:
                row.append('-'.join(sym('프라이머리', k) for k in extk.split('|')))
            st['prim'].append({'r': row, 'kind': kd, 'virt': 1} if virt else {'r': row, 'kind': kd})
    return st


def _prim_nodes(cnode, ckey, out, kind='any'):
    """사이클 노드 → 프라이머리 노드들 [(표기, 노드, 종류, 연장표기)] — 못 나눈 사이클 마디는 그 노드 자체(li = 0, 행 없이 아래만 셈)"""
    if not cnode['kids']:
        out.append((ckey, cnode, kind, None))
        return
    if cnode.get('ext'):
        for k2, ch in cnode['kids']:
            _prim_nodes(ch, k2, out, _kind_of(k2, cnode['pat']))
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


def _pieces(P, C, s, e, d, lo, hi, early=False):
    """s~e 를 lo~hi 크기 조각(방향 번갈음, 끝 = 극점)으로 — 한 덩어리로 뭉치면 문턱을 낮춰 가며 가장 큰 되돌림부터 나눔"""
    pv = sorted([(i, 1) for i in P.ph if s < i < e] + [(i, -1) for i in P.pl if s < i < e])
    sl = _seg_legs(C, C, ([] if early else [(s, -d)]) + pv + [(e, d)], lo, hi)
    if sl and sl[-1][0] < e:
        sl = sl + [(e, -sl[-1][1])]
    if len(sl) > 2:
        return sl
    for k in (.2, .15, .12, .1, .08, .06, .05, .04, .03, .02):
        q = [(s + i, t) for i, t in pivots(C[s:e + 1], C[s:e + 1], k)]
        if len(q) >= 4 and q[0][0] == s and q[-1][0] == e:
            return q
    return sl


def _fill(P, C, T, s, e, d, live, out, li, early=False):
    """규칙대로 못 나눈 구간 = 억지 표기 없이 작은 조각마다 1~5 / A·B·C 만 셈(조각 자체는 표기 없음, 사용자 12/17·12/24 빈 구간 방지)"""
    for (a, _), (b, t) in zip(*(lambda q: (q, q[1:]))(_pieces(P, C, s, e, d, D_LEVELS[li][1], D_LEVELS[li][2], early))):
        lv_ = live and b == e
        x = P.wave(li, a, b, t, 'any', lv_)
        if x is not None and x[1]['kids']:
            stack = [x[1]]
            while stack:
                nd = stack.pop()
                if nd.get('ext') and nd['li'] == li:
                    stack += [g for _, g in nd['kids']]
                else:
                    for k2, ch in nd['kids']:
                        _rows(ch, T, D_LEVELS, k2, out)
        elif li == 0:
            _fill(P, C, T, a, b, t, lv_, out, 1)


def _term(deg, r):
    """행의 연장 경로를 푼 실제 자리: 연장 안 마지막(5·C)은 속한 파동의 끝 → (경로, 표기 key)"""
    ks = [_unsym(deg, x) for x in (r[6].split('-') if len(r) > 6 and r[6] else [])] + [_unsym(deg, r[1])]
    while len(ks) > 1 and ks[-1] in ('5', 'C'):
        ks.pop()
    return ks[:-1], ks[-1]


_NEXT = {'1': '2', '2': '3', '3': '4', '4': '5', '5': 'A', 'A': 'B', 'B': 'C', 'C': '1'}


def _sib_ok(g, rows, r, path, k0, d, C, tix, ex, n):
    """r 을 극점 ex 에서 끝내고 다음 파동을 붙여도 같은 묶음(1~5 / A~C)의 규칙이 지켜지나"""
    seq, dp, st = [], len(path), r[3]
    rows = rows[:next(i for i, x in enumerate(rows) if x is r) + 1]
    for x in reversed(rows):                              # 같은 묶음의 앞 형제(연장은 한 파동으로)
        ks = [_unsym(g, q) for q in (x[6].split('-') if len(x) > 6 and x[6] else [])] + [_unsym(g, x[1])]
        if ks[:dp] != path or len(ks) <= dp or (x is not r and x[0] != st):
            break
        if seq and seq[0][0] == ks[dp]:
            seq[0][1] = x[3]
        else:
            seq.insert(0, [ks[dp], x[3]])
        st = x[3]
        if ks[dp] in '1A' and (len(ks) == dp + 1 or ks[dp + 1] in '1A'):
            break
    ks = ''.join(q for q, _ in seq)
    full = '12345' if k0 in '12345' else 'ABC'
    if not seq:
        return False
    if not full.startswith(ks) or any(q[1] not in tix for q in seq):
        return False
    up = 1 if seq[0][0] in '12345' else -1
    xs = [up * math.log(C[tix[q[1]]]) for q in seq] + [up * math.log(C[ex])]
    pats = ('imp', 'diag') if up == 1 else ('zz',)
    if all(_rules(p, xs, False) is None for p in pats):
        return False
    if len(ks) == len(full):
        return True
    far = (min if d > 0 else max)(C[ex:n])
    return any(_rules(p, xs + [up * math.log(far)], True) is not None for p in pats)


def _sib_all(g, rows, r, d, C, tix, ex, n):
    """연장 안쪽 묶음부터 바깥 묶음까지 모두 규칙 확인"""
    ks = [_unsym(g, q) for q in (r[6].split('-') if len(r) > 6 and r[6] else [])] + [_unsym(g, r[1])]
    return all(_sib_ok(g, rows, r, ks[:i], ks[i], d, C, tix, ex, n) for i in range(len(_term(g, r)[0]), len(ks)))


def _settle(P, C, T, res):
    """사용자 12/24 '하락세면 최저점이 무조건 C, 더 낮은 저점이 나오면 C 이동': 진행 중 파동의 끝 = 오늘이 아니라 지금까지의 극점(최저·최고 종가일).
    극점 뒤 반대 움직임이 23.6%↑(또는 등급 기간 하한)이고 하위도 거기서 5·C 로 끝났으면 그 파동을 거기서 끝내고 다음 파동을 진행 중으로.
    매 빌드 다시 세므로 극점이 깨지면 다음 파동은 사라지고 C(5)가 새 극점으로 옮겨 감."""
    n, tix = len(C), {t[0]: i for i, t in enumerate(T)}
    G = [g for g, _, _ in D_LEVELS]
    for li, g in enumerate(G):
        rows = res[g]
        rows.sort(key=lambda x: (x[3], x[0]))
        if not rows or not rows[-1][2] or rows[-1][3] not in tix:
            continue
        r = rows[-1]
        s, d = tix[r[3]], 1 if r[4] else -1
        ex = max(range(s, n), key=lambda i: (d * C[i], i))
        if ex == s:
            continue
        r[0] = T[ex][0]
        if ex == n - 1:
            continue
        back = max(d * (C[ex] - C[i]) for i in range(ex, n)) / abs(C[ex] - C[s])
        if back < CONFIRM and n - 1 - ex < max(D_LEVELS[li][1], 2):
            continue
        bad = False
        for k in G[li + 1:]:                              # 아래 모든 등급이 그 극점에서 5·C 로 끝났을 때만(아니면 이 파동은 진행 중)
            low = [x for x in res[k] if r[3] <= x[3] < r[0] <= x[0]]
            if low and not (bool(low[-1][4]) == bool(r[4]) and _term(k, low[-1]) in (([], '5'), ([], 'C'))):
                bad = True
            elif low and not _sib_all(k, sorted(res[k], key=lambda x: (x[3], x[0])), low[-1], d, C, tix, ex, n):
                bad = True
        if bad:
            continue
        w = P.wave(li, ex, n - 1, -d, 'any', True)
        if w is None:
            continue
        path, k0 = _term(g, r)
        if not _sib_all(g, rows, r, d, C, tix, ex, n):
            continue
        r[2] = 0
        for k in G[li + 1:]:                              # 극점 뒤 하위는 새 파동 기준으로 다시
            keep = []
            for x in res[k]:
                if x[3] >= r[0]:
                    continue
                if x[0] > r[0]:
                    x[0] = r[0]
                x[2] = 0 if x[0] == r[0] else x[2]
                keep.append(x)
            res[k] = keep
        nx = [T[n - 1][0], sym(g, _NEXT[k0]), 1, r[0], int(d < 0), 1 if w[1].get('long') else 0]
        if path and k0 not in ('5', 'C'):
            nx.append('-'.join(sym(g, q) for q in path))
        rows.append(nx)
        # 새 파동의 끝도 지금까지의 극점
        q = max(range(ex, n), key=lambda i: (-d * C[i], i))
        nx[0] = T[q][0]
        o, st = {}, [w[1]]
        while st:
            nd = st.pop()
            if nd.get('ext') and nd['li'] == li:
                st += [c for _, c in nd['kids']]
            else:
                for k2, ch in nd['kids']:
                    _rows(ch, T, D_LEVELS, k2, o)
        for k in G[li + 1:]:
            res[k] += o.get(k, [])


def _cyc_ext(res, daily):
    """진행 중 사이클도 끝 = 지금까지의 극점 종가일(오늘 아님, 사용자 12/24)"""
    rows = res.get('사이클') or []
    if not rows or not rows[-1][2] or rows[-1][3] < daily[0]['time']:
        return
    r = rows[-1]
    d = 1 if r[4] else -1
    q = [b for b in daily if b['time'] > r[3]]
    if q:
        r[0] = max(q, key=lambda b: (d * b['close'], b['time']))['time']


def _low_c(res, daily):
    """제1원칙을 모든 등급에 똑같이(사용자 12/24 '예외는 절대 없다'): 5 고점 뒤 최저 종가가 'A 안의 A·B·C'(연장)로 끝났으면
    A 묶음을 풀어 그 저점 = 그 등급 C, 그 뒤 반등 B → 새 1(후보), 이어진 C → 2. 저점이 깨지면 다음 계산에서 C 가 그리로 옮겨 감."""
    cl = [(b['time'], b['close']) for b in daily]
    for g, rows in res.items():
        rows.sort(key=lambda x: (x[3], x[0]))
        ks = [[_unsym(g, q) for q in (r[6].split('-') if len(r) > 6 and r[6] else [])] + [_unsym(g, r[1])] for r in rows]
        t5 = [i for i, k in enumerate(ks) if set(k) == {'5'} and rows[i][4] and not rows[i][2]]
        if not t5 or t5[-1] == len(rows) - 1:
            continue
        top = t5[-1]
        w = [(c, t) for t, c in cl if t >= rows[top][0]]
        if not w or rows[top][0] < cl[0][0]:
            continue
        m = min(c for c, _ in w)
        lo = max(t for c, t in w if c == m)
        z = [i for i in range(top + 1, len(rows)) if rows[i][0] == lo and not rows[i][4]]
        if not z:
            continue
        z = z[-1]
        k = ks[z]
        if 'A' not in k or any(q not in 'AC' for q in k) or 'C' not in k:
            continue                                      # 이미 C 로만 끝남 / 안을 못 나눈 첫 하락 A(5 다음은 반드시 A)
        new = {}
        for i in range(z, top, -1):                       # 저점에서 끝나는 A 묶음마다 그 한 층을 없앰
            cut = [j for j, q in enumerate(k) if q == 'A' and ks[i][:j + 1] == k[:j + 1]]
            if not cut or (i < z and rows[i][0] != rows[i + 1][3]):
                break                                     # 앞 형제(바깥 층 A·B)·빈 구간 너머 옛 묶음은 그대로
            new[i] = [q for j, q in enumerate(ks[i]) if j not in cut]
        if any(not v for v in new.values()):
            continue
        px = dict(cl)
        ends = [px[rows[i][0]] for i in range(top, z) if not rows[i][4] and rows[i][0] in px]
        ok = not ends or m < min(ends)                    # C 는 앞 저점보다 반드시 낮아야 함(같은 값이면 풀지 않음)
        for i in range(z + 1, len(rows)):                 # 저점 뒤: 같은 층의 B → 1, C → 2
            j = next((j for j, q in enumerate(ks[i]) if q != (k[j] if j < len(k) else None)), None)
            if j is None or j >= len(k) or k[j] != 'A' or ks[i][j] not in 'BC':
                ok = False
                break
            new[i] = [{'B': '1', 'C': '2'}[ks[i][j]]] + ks[i][j + 1:]
        if not ok:
            continue
        for i, v in new.items():
            rows[i][:] = rows[i][:1] + [sym(g, v[-1])] + rows[i][2:6] + (['-'.join(sym(g, q) for q in v[:-1])] if len(v) > 1 else [])


def _hyp4(p, up):
    """네 파동(전전전·전전·전·마지막)의 꼭지 p0..p4 를 한꺼번에 비교 → {가능한 표기: (성립 1 / 후보 0, 확인 가격)} (사용자 12/24)"""
    p0, p1, p2, p3, p4 = p
    o = {}
    if up:
        if p3 < p1 and p2 < p0:
            o['1'] = (int(p4 > p2), p2)                        # 전파동 = 새 저점 C → 새 상승(B 고점을 넘어야 확정)
        if p3 > p1:
            o['3'] = (int(p4 > p2), p2)                        # 전파동이 전전파동 시작을 지킴
            if p2 > p0 and p3 > p0:
                o['5'] = (int(p4 > p2), p2)                    # 전파동이 1파 고점(전전전파동 시작)을 안 건드림
        if p4 < p2:
            o['B'] = (1, p2)
    else:
        if p3 > p1:
            o['A'] = (1, p2)                                   # 전파동 = 새 고점 5
        if p3 < p1:
            o['C'] = (int(p4 < p2), p2)
        if p4 > p2:
            o['2'] = (1, p2)                                   # 전파동 = 1, 그 시작점을 지킴
        if p2 > p0 and p3 > p1 and p4 > p1:
            o['4'] = (1, p1)
    return o


def _last4(res, close):
    """등급마다 마지막 파동을 같은 층의 앞 세 파동과 비교: [등급, 표기, 시작일, 성립 1/후보 0, 확인 가격, 취소 가격(시작점), 다른 가능 표기]"""
    out = []
    for g, rows in res.items():
        rows = sorted(rows, key=lambda x: (x[3], x[0]))
        if not rows:
            continue
        key = lambda r: [_unsym(g, q) for q in (r[6].split('-') if len(r) > 6 and r[6] else [])] + [_unsym(g, r[1])]
        dp, z = len(key(rows[-1])), []
        for r in rows:                                          # 더 깊은 연장 마디는 한 파동으로 합침
            k = key(r)
            t, deep = k[:dp], len(k) > dp
            if deep and z and z[-1][4] and z[-1][0] == t and z[-1][2] == r[3]:
                z[-1][2] = r[0]
            else:
                z.append([t, r[3], r[0], int(t[-1] in '135B') if deep else r[4], deep])
        z = z[-4:]
        if len(z) < 4 or any(a[2] != b[1] or bool(a[3]) == bool(b[3]) for a, b in zip(z, z[1:])):
            continue
        ds = [z[0][1]] + [q[2] for q in z]
        if any(d not in close for d in ds):
            continue
        p = [close[d] for d in ds]
        h, own = _hyp4(p, bool(z[-1][3])), z[-1][0][-1]
        ok = h.get(own) or ((int(p[4] > p[2]) if own in '135' else 1), p[2])
        out.append([g, own, z[-1][1], ok[0], ok[1], p[3], [k for k in h if k != own]])
    return out


def _ends(res):
    """끝난 A·1·3 이 추세의 극점인데 하위 등급 끝이 없으면(안을 못 나눔) 그 하위 등급의 끝 글자: 하락 = C, 상승 = 5 (모든 파동 안은 C·5 로 끝남)"""
    out = []
    G = [g for g in ORDER[:4] if res.get(g)]
    for i, g in enumerate(G[:-1]):
        for r in res[g]:
            if not any(x[0] == r[0] and x[4] == r[4] for h in G[i + 1:] for x in res[h]):
                out.append([G[i + 1], r[0], sym(G[i + 1], '5' if r[4] else 'C'), int(r[4])])
    return out


def _one_state(res, daily):
    """마지막 파동 판정(사용자 12/24 '최종 파동이 전파동·전전파동까지 영향'): C 저점 뒤 새 상승 묶음마다
    [등급, 1파 시작일, B 고점(넘으면 1 확정), C 저점(종가로 깨면 1 취소 → B), 확정 1 / 후보 0]"""
    cl = {b['time']: b['close'] for b in daily}
    out = []
    for g, rows in res.items():
        rows = sorted(rows, key=lambda x: (x[3], x[0]))
        i = len(rows) - 1
        while i >= 0 and _term(g, rows[i])[0] == [] and _term(g, rows[i])[1] in '2345':
            i -= 1
        if i < 1 or _term(g, rows[i]) != ([], '1') or rows[i - 1][4] or rows[i - 1][0] != rows[i][3]:
            continue
        up = next((x for x in reversed(rows[:i]) if x[4]), None)
        if up is None or _unsym(g, up[1]) != 'B' or up[0] not in cl or rows[i][3] not in cl:
            continue
        s0 = rows[i][3]
        top = max(v for t, v in cl.items() if t >= s0)
        out.append([g, s0, cl[up[0]], cl[s0], int(top > cl[up[0]])])
    return out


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
    for g, d_, lab, up, *_ in (pins or []):   # 5번째 = 고정점 만든 날(빌드 시점별 다시 세기용, 12/20)
        b = tix.get(d_)
        if b is None:
            continue
        f, ban = pz.setdefault(g, (set(), set()))
        (ban if lab == '-' else f).add(b)
    if n >= 30:
        C = [b['close'] for b in daily]
        th = 0.5 * statistics.median([abs(C[i + 1] / C[i] - 1) for i in range(n - 1)] or [0.01])
        # 제1원칙: 사상 최고 종가 = 인터·마이너도 5 끝, 사상 최저 = C 끝
        q_ = {tix[x]: k for x, k in zip(ws.get('ext') or [], 'hl') if x in tix}
        P = _Parser(C, C, D_LEVELS, max(th, 0.002), pz, depth=DAY_EXT, req={g: dict(q_) for g in ('인터미디에이트', '마이너')})   # 일봉 등급은 연장 한 단계(M3-1)까지
        T = [(t, t) for t in dates]
    prims = ws.get('prim', [])
    for p in prims:
        r, kind, virt = list(p['r']), p['kind'], p.get('virt')
        if not virt:                       # virt = 사이클을 못 나눈 자리: 프라이머리 행 없이 아래 등급만 셈
            res['프라이머리'].append(r)
        if n < 30:
            continue
        early = r[3] < dates[0]
        if early and not ((r[5] or virt) and (r[2] or r[0] >= dates[0])):
            continue                       # 창 앞에서 시작 = 시작부터 못 셈(미분할 프라이머리면 아래에서 창 안 조각만 셈 — Vertiv ① 2022~, 12/18)
        s = 0 if early else near(r[3])
        e = n - 1 if r[2] else near(r[0])
        if s is None or e is None or e <= s:
            continue
        d = 1 if r[4] else -1
        # 경계 = 그 근처 일 종가 극점(주봉 날짜 = 주중 극점일이라 대개 그대로)
        rr = None
        for kd in (kind,):          # 종류 고정(충격 자리는 충격·대각만) — 못 세면 규칙 완화·미분할로
            if rr is None and not early:
                rr = P.wave(0, s, e, d, kd, bool(r[2]))
        if rr is None or (rr[1].get('long') and not rr[1]['kids']):
            # 프라이머리를 인터미디에이트로 못 나눔(예: 등급 기간 하한에 못 미치는 급한 되돌림 — Tenable 2025-04~07, 12/18)
            # → 미분할 표시하고, 그 구간을 인터미디에이트 한 파동으로 보고 안의 마이너만 씀(인터 행 없음 — 화면 빈 구간 방지)
            if not virt:
                r[5] = 1
                res['프라이머리'][-1] = r
            r1 = None if early else P.wave(1, s, e, d, kind, bool(r[2]))
            o1 = {}
            def down1(nd):
                if nd.get('ext'):
                    for _, ch in nd['kids']:
                        down1(ch)
                else:
                    for k2, ch in nd['kids']:
                        _rows(ch, T, D_LEVELS, k2, o1)
            if r1 is not None and r1[1]['kids']:
                down1(r1[1])
                res['마이너'] += o1.get('마이너', [])
            else:
                _fill(P, C, T, s, e, d, bool(r[2]), o1, 0, early)
                for g in ('인터미디에이트', '마이너'):
                    res[g] += o1.get(g, [])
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
    if n >= 30:
        # 못 나눈 긴 인터미디에이트(상한 25일 초과 — 휴림로봇 (5) 3,170→21,500 76일 등, 12/18) = 표기는 그대로 두고
        # 그 안을 인터미디에이트 크기 조각으로 나눠 조각마다 마이너만 셈(종류 자유) — 화면 빈 구간 방지
        ilo, ihi = D_LEVELS[1][1], D_LEVELS[1][2]
        have = sorted((x[3], x[0]) for x in res['마이너'] if not x[5])
        for x in list(res['인터미디에이트']):
            if x[3] not in tix or x[0] not in tix:
                continue
            s, e = tix[x[3]], tix[x[0]]
            if e - s <= ihi:
                continue
            cov = sum(max(0, min(tix[b_], e) - max(tix[a_], s)) for a_, b_ in have if a_ in tix and b_ in tix)
            if cov >= (e - s) / 2:
                continue                   # 안을 나뉜 마이너가 절반 넘게 덮으면 그대로(미분할 표시가 없어도 마이너가 거의 없으면 같음 — Huntington (5) 20개월)                   # 미분할 표시가 없어도 안에 마이너가 하나도 없으면 같음(Huntington (5) 20개월)
            d = 1 if x[4] else -1
            pv_ = sorted([(i, 1) for i in P.ph if s < i < e] + [(i, -1) for i in P.pl if s < i < e])
            sl = _seg_legs(C, C, [(s, -d)] + pv_ + [(e, d)], ilo, ihi)
            if sl and sl[-1][0] < e:               # 마지막 조각이 끝까지 못 가면(끝이 극점 아님) 남은 끝을 한 조각으로(진행 중 파동 유지 — 코디, 12/18)
                sl = sl + [(e, -sl[-1][1])]
            o1 = {}
            for (a_, ta), (b_, tb) in zip(sl, sl[1:]):
                y = P.wave(1, a_, b_, tb, 'any', bool(x[2]) and b_ == e)
                if y is None:
                    continue
                stack = [y[1]]
                while stack:
                    nd = stack.pop()
                    if nd.get('ext'):
                        stack += [g_ for _, g_ in nd['kids']]
                    else:
                        for k2, ch in nd['kids']:
                            _rows(ch, T, D_LEVELS, k2, o1)
            if o1.get('마이너'):              # 그 안 기존 마이너(긴 미분할·몇 개 안 되는 것)는 새로 센 것으로 바꿈
                res['마이너'] = [m for m in res['마이너'] if not (m[3] >= x[3] and m[0] <= x[0])] + o1['마이너']
    if n >= 30:
        _settle(P, C, T, res)
        _cyc_ext(res, daily)
        _low_c(res, daily)
    one = _last4(res, dict(ws.get('px') or [], **{b['time']: b['close'] for b in daily})) if n >= 30 else []
    cand = [x for x in _one_state(res, daily) if not x[4]] if n >= 30 else []   # B 고점을 아직 못 넘은 새 1~5 묶음 = 후보(하락세가 끝났다고 확정 안 됨)
    lv = [[g, sorted(res[g], key=lambda x: (x[3], x[0]))] for g in ORDER if res.get(g)]
    cur = []
    for g, rows in lv:
        if rows and rows[-1][2]:
            x = rows[-1]
            cur.append([g, (x[6] + '-' + x[1]) if len(x) > 6 else x[1], x[3]])
    # 일봉 등급 [등급, 하한, 상한](거래일) — 화면(anchorEW)이 빈 구간을 셀 때 씀: 기간은 D_LEVELS·MIN_TOL 에서만 정함(사용자 12/25)
    ew = {'lv': lv, 'cur': cur, 'dl': [[g, max(1, math.ceil(lo * MIN_TOL)), hi] for g, lo, hi in D_LEVELS[1:]],
          'cf': CONFIRM}   # 되돌림이 파동 폭의 이 비율 미만 = 큰 변동 없는 한 파동(상위 파동과 길이가 같을 수 있음, 사용자 12/25)
    if one:
        ew['w4'] = one
    en = _ends(res)
    if en:
        ew['end'] = en
    if cand:
        ew['cand'] = [x[:4] for x in cand]
    if pins:
        st = []
        dl = dict((g, rows) for g, rows in lv)
        for g, d_, lab, up, *_ in pins:
            rows = [x for x in dl.get(g, []) if x[0] == d_ and not x[2]]
            if lab == '-':
                st.append([g, d_, 0 if rows else 1])
            else:
                st.append([g, d_, 1 if any(x[1] == lab for x in rows) or (lab == '' and rows) else 2 if rows else 0])
        ew['pin'] = st
    return ew
