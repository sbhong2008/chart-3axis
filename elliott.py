"""엘리엇 파동 다층(프랙탈) 엔진 — 파이썬에서만 계산하고 결과를 종목 데이터(ew)로 내보냄.

원칙(R.N. 엘리엇 『파동 이론』, 프로스트·프렉터 정리):
- 상승(충격) 파동 1개 = 하위 등급 5개(1-2-3-4-5), 조정 파동 1개 = 하위 등급 3개(A-B-C; 삼각형은 5개).
- 3대 규칙: 2파는 1파 시작을 넘어 되돌리지 않음 · 3파는 1·3·5파 중 가장 짧지 않음 · 4파는 1파 영역에 들어가지 않음.
- 등급: 작은 꺾임(지그재그) → 마이뉴트 → 마이너 → 인터미디에이트(일봉 2년),
        주봉 10년 → 프라이머리 → 사이클.
- 매 빌드마다 처음부터 다시 셈(현재 시점 재계산). 마지막 파동은 '진행 중'.

방법: 등급 k 의 꺾임(피벗)은 등급 k-1 꺾임 중에서 고른다(포함 관계가 보장됨).
등급 k 의 한 파동이 하위 파동 몇 개(m, 홀수)를 묶는지와 가격 규칙으로 점수를 매기고,
1→2→3→4→5→A→B→C 순서(방향 d = 1파 방향)를 지키는 해석 중 점수가 가장 높은 것을 빔 탐색으로 고른다.
"""
import copy
import sys
import math
import statistics

POS = ['1', '2', '3', '4', '5', 'A', 'B', 'C']
# 등급별 표기(프로스트·프렉터 표준, 11/28 사용자 결정)
DEG = {
    '마이뉴트': (['i', 'ii', 'iii', 'iv', 'v'], ['a', 'b', 'c', 'd', 'e', 'x', 'w', 'y', 'z']),
    '마이너': (['1', '2', '3', '4', '5'], ['A', 'B', 'C', 'D', 'E', 'X', 'W', 'Y', 'Z']),
    '인터미디에이트': (['(1)', '(2)', '(3)', '(4)', '(5)'], ['(A)', '(B)', '(C)', '(D)', '(E)', '(X)', '(W)', '(Y)', '(Z)']),
    '프라이머리': (['①', '②', '③', '④', '⑤'], ['Ⓐ', 'Ⓑ', 'Ⓒ', 'Ⓓ', 'Ⓔ', 'Ⓧ', 'Ⓦ', 'Ⓨ', 'Ⓩ']),
    '사이클': (['I', 'II', 'III', 'IV', 'V'], ['A', 'B', 'C', 'D', 'E', 'X', 'W', 'Y', 'Z']),
}
DAILY_DEG = ['마이뉴트', '마이너', '인터미디에이트']
ORDER = ['사이클', '프라이머리', '인터미디에이트', '마이너', '마이뉴트']
WEEKLY_DEG = ['프라이머리', '사이클']
WK_TH = (1.5, .06, .30)       # 주봉 지그재그 문턱 = 최근 1년 주봉 변동폭 중앙값 × k (하한·상한)
WK_KS = (1.5, 2.0, 2.5)        # 합의안을 고를 주봉 문턱 배수들
WEEK_DEG0 = '인터미디에이트'   # 장기 자료가 있으면 인터미디에이트는 주봉 첫 등급(프라이머리·사이클과 한 줄기)


def sym(deg, key):
    """key: '1'~'5' 충격, 'A'~'E'·'X' 조정, 'W'·'Y'·'Z' 콤보(이중 W-X-Y·삼중 W-X-Y-X-Z) → 등급별 표기"""
    imp, cor = DEG[deg]
    return imp[int(key) - 1] if key.isdigit() else cor['ABCDEXWYZ'.index(key)]


# ---------- 지그재그 (마지막 진행 중 극점은 '미확정' 피벗으로 붙임) ----------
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
    # 첫 피벗 앞의 시작점: 반대쪽 극점
    if P and P[0][0] > 0:
        f = P[0]
        if f[1] == 'H':
            j = min(range(0, f[0]), key=lambda k: L[k]); P.insert(0, (j, 'L', L[j]))
        else:
            j = max(range(0, f[0]), key=lambda k: H[k]); P.insert(0, (j, 'H', H[j]))
    if P:
        lt = 'L' if P[-1][1] == 'H' else 'H'
        if ei > P[-1][0]:
            P.append((ei, lt, L[ei] if lt == 'L' else H[ei]))   # 미확정(진행 중) 극점
    return P


def auto_th(H, L, C, k, lo, hi):
    r = [(h - l) / c for h, l, c in zip(H[-250:], L[-250:], C[-250:]) if c]
    return max(lo, min(hi, k * statistics.median(r))) if r else lo


# ---------- 한 등급 세기 ----------
# 하위 파동 수(m)별 점수: 충격(1·3·5·C)=5개(연장 9개), A=5 또는 3(플랫), 조정(2·4·B)=3개(삼각형 5·복합 7).
# m=1(하위 구조 없음)은 감점 → 상위 등급은 하위 파동을 묶어서 만들어짐
SUB_MOT = {5: 3.0, 9: 2.5, 7: 0.5, 3: -3.0, 1: -3.0, 11: 0.5}
SUB_A = {5: 3.0, 3: 2.5, 7: 1.0, 9: 1.0, 1: -3.0, 11: 0.5}
SUB_COR = {3: 3.0, 5: 2.0, 7: 2.0, 1: -2.5, 9: 0.5, 11: 0.5}
K_BEAM = 3
TREND_W = 0.25       # 추세 파동(1·3·5) 크기 가점·조정 파동 크기 감점
OVER_MAX, OVER_W = 0.38, 8.0   # 조정이 시작점을 넘는 폭(확장 플랫) 상한·감점
DEV_MAX, DEV_W = 0.6, 4.0      # 조정 끝이 구간 극점에서 떨어진 정도 상한·감점
LIVE_W = 4.0                   # 진행 중 파동이 이미 반대 꼭지를 넘었을 때 감점
TRI_EXT = True                 # 역대칭·오름새·내림새 삼각형도 인정
TRI_FLAT = 0.1                 # 오름새·내림새 삼각형: 평평한 변 허용 폭(a파 크기 대비)
DIAG_PEN = 3.0                 # 대각 삼각형(4파의 1파 영역 침범 예외) 감점, None = 허용 안 함
WK_RG = False                  # 주봉 등급에도 다시 묶기·얕은 조정 지침 적용
TAIL_ABC = True                # 끝 구간(마지막 상승 5파 뒤) 다시 세기: 규칙을 지키는 가장 세밀한 해석, 깨지면 큰 A·B·C(tail_abc)
VIS_ABC = True                 # 화면 등급(마이너) 원칙: 5파 뒤 조정 = 같은 등급 A·B·C(vis_abc)
SUBDIV = True                  # 안 쪼개진 마이너 파동을 지그재그 다리로 마이뉴트 나눔
PROP_W, PROP_K = 1.0, 1.1      # 등급 비례: 1·3·5파 안 되돌림이 2·4파의 1.1배를 넘으면 감점(일봉)
PART_TM, PART_TW = .2, .5     # 진행 중 충격 묶음: 끝난 2·4파 기간이 앞 파동의 20% 미만이면 감점(시간 조정 부족)
SHALLOW_W = 1.0               # 얕고 짧은 2·4파 감점(조정 미완)
REGROUP = True                 # 상위 파동 안 하위 수를 원칙(충격 5·조정 3)대로 다시 묶기
EXT_FIT = False                # 연장 묶음 안 하위 수 구조(5-3-5-3-5 등)까지 맞아야 연장 표기
ENF_MERGE = False              # 주봉 완료 파동 위반: True = 하위 다리를 합쳐 고침(전환점 손실), False = 틀린 하위 라벨 숨김
ENFORCE = True                 # 불변 원칙 강제: 상위 경계에서 1(A)부터·3대 규칙 위반 라벨은 그 안에서 다시 묶음
WK_EXT = True                  # 주봉 등급: 하위가 원칙보다 많으면(연장) 전환점은 그대로 두고 라벨만 '(3)-1~5'처럼 연장 표기
CH_W, VOL_W, EXT_W = 0.5, 0.5, 0.5   # 궤도선·거래량·연장 뒤 되돌림 지침 가중치
FIB_W = 0.5                    # 피보나치·교대 지침 가중치
B_MAX, B_HARD, B_W = 1.38, 1.618, 20.0   # 조정 안 B파: A의 138.2%부터 감점, 161.8% 초과 불가
BAR_START = False
WK_BAR = False                 # 주봉 등급: 충격 극점을 실제 봉으로 확인
RESTART = 6.0                  # 규칙상 이어갈 수 없을 때 새로 세기 감점
FLIP5 = True                   # 5파 뒤 반대 방향 새 충격 1파 허용(상위 5파 → A의 하위 1~5). False 는 주봉 큰 전환점 77→70% 하락 — 화면 등급은 vis_abc 로 강제
MINUTE_OUT = False             # 마이뉴트 등급 내보내기(일봉 자료로는 하루 미만을 못 셈 → 끔)
MINOR_MAX = 10                 # 마이너 파동 최대 기간(거래일) — 넘으면 안을 나눠 연장 표기
UNIT_K = 0.5                   # 다시 세기 단위 다리 문턱 = 일봉 지그재그 문턱 × 0.5(중앙값 약 3거래일 — 마이너 1일~1주, 사용자 11/30)
CLOSE_SKEL = True              # 일봉 파동 꼭지점 = 종가(고가·저가 아님)
BULL_W = 3.0                   # 하락 충격(하락 추세 1~5)으로 세기 시작 감점 — 주식 장기 추세는 상승(하락은 조정 A·B·C). 4대 지수 큰 전환점 점수 변화 없음


def count_level(P, rmq, restart=False, cut=(), bar=False, vol=None, sh=True, pc=None):
    """P: 교대 피벗 [(i, 'H'|'L', 가격)]. 반환: 다리 목록 [(시작피벗, 끝피벗, pos, d)] (마지막 다리 = 진행 중)."""
    n = len(P)
    if n < 4:
        return []
    v = [math.log(p[2]) for p in P]                          # 로그 가격(장기 차트 비율 비교)
    vc = [math.log(pc(p)) for p in P] if pc else v           # 피벗 날의 일 종가(로그) — '가장 짧은 파동' 판정용
    unit = statistics.median(abs(v[i + 1] - v[i]) for i in range(n - 1)) or 1e-9
    up = [p[1] == 'L' for p in P]   # 이 피벗에서 시작하는 다리가 상승인가

    def ext(j, k, sg, bar=False):
        """피벗 j~k 구간 sg 방향 극값(+1 최고, -1 최저). 기본 = 이 등급 피벗(하위 파동 경계) 중, bar=True = 실제 봉 전체"""
        if bar:
            return math.log(rmq(P[j][0], P[k][0], sg))
        xs = [v[x] for x in range(j, k + 1) if P[x][1] == ('H' if sg > 0 else 'L')]
        return (max(xs) if sg > 0 else min(xs)) if xs else v[j]

    def valid(j, k, pos, d, final):
        """다리 j→k 가 pos 파동이 될 수 있는가 → None(불가) 또는 감점(0 이하).
        충격(1·3·5·C)·A: 시작 = 구간 반대 극점, 끝 = 구간 극점(하위 파동 경계 기준, 진행 중이면 시작만).
        조정(2·4·B): 시작을 넘는 폭(확장 플랫)·끝이 극점에서 먼 정도(삼각형 제외)만큼 감점."""
        if cut and any(j < c < k for c in cut):
            return None                                      # 상위 등급 경계를 가로지르는 다리 불가(프랙탈: 상위 경계 = 하위 경계)
        ld = leg_dir(pos, d)
        if pos in (0, 2, 4, 5, 7):
            if ld * (ext(j, k, -ld, bar or BAR_START) - v[j]) < 0:
                return None                                  # 충격 시작 = 구간 반대 극점(BAR_START면 실제 봉 기준)
            if ld * (v[k] - ext(j, k, ld, bar)) >= 0:
                return 0.0
            if not final:
                return None
            # 진행 중 충격이 이미 더 높은(낮은) 꼭지를 지나 되밀림 = 꼭지에서 끝났을 가능성이 큼 → 감점
            size = abs(ext(j, k, ld, bar) - v[j]) or 1e-9
            return -(LIVE_W + 8.0 * ld * (ext(j, k, ld, bar) - v[k]) / size)
        size = abs(ext(j, k, ld, True) - v[j]) or 1e-9
        over = max(0.0, ld * (v[j] - ext(j, k, -ld, True))) / size
        if over > OVER_MAX:
            return None
        pen = -OVER_W * over
        if final:
            return pen - (LIVE_W + 8.0 * over if over > 0 else 0.0)   # 진행 중 조정이 이미 시작점을 넘었으면 = 새 극점(앞 파동 연장)일 가능성이 큼
        if ld * (v[k] - v[j]) <= 0:
            return None
        dev = ld * (ext(j, k, ld, True) - v[k]) / size
        if k - j == 5 and dev > 0.25 and inner_triangle(j):
            return pen                                       # 수렴 삼각형은 끝이 극점에서 멀어도 됨
        if dev > DEV_MAX:
            return None                                      # 지그재그·플랫은 끝이 구간 극점 근처
        return pen - DEV_W * dev

    def leg_dir(pos, d):
        return d if pos % 2 == 0 else -d

    def check(pos, d, b, final):
        """b: 이번 사이클 경계 피벗 [b0..b8] (없으면 None). pos 다리를 막 끝냈을 때 가격 규칙. 반환: 점수 가감 또는 None(위반)."""
        g = lambda x: v[b[x]] if b[x] is not None else None
        s = 0.0
        if pos == 1 and g(0) is not None and d * (ext(b[1], b[2], -d) - g(0)) <= 0:
            return None                                      # 2파(가장 깊은 곳)가 1파 시작을 넘음
        if pos == 3 and g(2) is not None and d * (ext(b[3], b[4], -d) - g(2)) <= 0:
            return None                                      # 4파가 3파를 100% 넘게 되돌림(3파 시작을 넘음) — 1·2파를 모를 때도 적용
        if pos == 2 and g(1) is not None and not final and d * (g(3) - g(1)) <= 0:
            return None                                      # 3파가 1파 끝을 못 넘음
        mm = lambda x: b[x + 1] - b[x] if b[x] is not None and b[x + 1] is not None else 1   # 다리 x의 하위 파동 수
        if pos == 3 and g(1) is not None and d * (ext(b[3], b[4], -d) - g(1)) <= 0:
            # 4파가 1파 영역 침범 = 원칙 위반. 예외: 대각 삼각형(쐐기 — 3파 < 1파로 좁혀지고, 각 파동이 3개짜리, 4파는 2파 끝 위)
            if g(0) is None or g(2) is None:
                return None
            w1_, w3_ = abs(g(1) - g(0)), abs(g(3) - g(2))
            if not (DIAG_PEN is not None and w3_ < w1_ and all(mm(x) in (1, 3) for x in range(4))
                    and d * (g(4) - g(2)) > 0):
                return None
            s -= DIAG_PEN
        if pos == 4 and all(b[x] is not None for x in range(6)):
            w1, w3, w5 = abs(g(1) - g(0)), abs(g(3) - g(2)), abs(g(5) - g(4))
            gc = lambda x: vc[b[x]]
            c1, c3, c5 = abs(gc(1) - gc(0)), abs(gc(3) - gc(2)), abs(gc(5) - gc(4))
            if c3 < c1 and c3 < c5:
                return None                                  # 3파 최단(일 종가 기준 — 장중 꼬리에 흔들리지 않게)
            if d * (ext(b[3], b[4], -d) - g(1)) <= 0 and not (w5 < w3 and mm(4) in (1, 3)):
                return None                                  # 대각 삼각형이면 5파도 좁혀지고 3개짜리여야 함
            if not final and d * (g(5) - g(3)) <= 0:
                s -= 1.5                                     # 5파 미달(절단)
            if w3 >= w1:
                s += 0.5
        if pos == 6 and g(5) is not None:
            ba = abs(ext(b[6], b[7], d) - g(6)) / (abs(g(6) - g(5)) or 1e-9)
            if ba > B_HARD:
                return None                                  # B파가 A파의 161.8% 초과
            s -= B_W * max(0.0, ba - B_MAX)                  # 138.2% 넘은 만큼 감점(확장 플랫)
        if pos == 7 and g(6) is not None and not final:
            s += 0.5 if d * (g(8) - g(6)) < 0 else -1.0      # C파가 A파 끝을 넘는가
            if g(5) is not None and abs(g(8) - g(7)) < 0.618 * abs(g(6) - g(5)):
                s -= 1.5                                     # C파가 A파의 61.8%도 안 됨
        # 실무 지침(프로스트·프렉터, 월가 관행) — 규칙이 아니라 '흔한 비율' 가점·감점(FIB_W)
        if FIB_W and not final:
            L_ = lambda x, y: abs(g(y) - g(x)) if g(x) is not None and g(y) is not None else None
            w1, w2, w3, w4, wa, wb, wc = L_(0, 1), L_(1, 2), L_(2, 3), L_(3, 4), L_(5, 6), L_(6, 7), L_(7, 8)
            if pos == 1 and w1 and w2 is not None:
                r = w2 / w1                                  # 2파 되돌림: 보통 50~61.8%(38.2~78.6%)
                s += FIB_W if .382 <= r <= .786 else -FIB_W if r < .236 else 0
            if pos == 2 and w1 and w3:
                r = w3 / w1                                  # 3파: 보통 1파의 1.618배 안팎
                s += FIB_W * .5 if 1.382 <= r <= 2.9 else 0
            if pos == 3 and w3 and w4 is not None:
                r = w4 / w3                                  # 4파 되돌림: 보통 23.6~50%, 14.6% 미만 = 조정 미완 가능
                s += FIB_W if .236 <= r <= .5 else -FIB_W if r > .618 or (sh and r < .146) else 0
                if w1 and w2 is not None and abs(w2 / w1 - r) > .15:
                    s += FIB_W * .5                          # 교대: 2파와 4파의 깊이가 다름
            if pos == 6 and wa and wb is not None:
                r = wb / wa                                  # B: 지그재그 38.2~78.6%, 플랫 90%↑ — 23.6% 미만은 드묾
                s += FIB_W * .5 if r >= .382 else -FIB_W if r < .236 else 0
            if pos == 7 and wa and wc:
                r = wc / wa                                  # C ≈ A (61.8~161.8%)
                s += FIB_W if .618 <= r <= 1.618 else 0
        t = lambda x: P[b[x]][0]
        if PROP_W and sh and not final and pos in (1, 3, 4) and all(b[x] is not None for x in range(pos + 2)):
            # 등급 비례(오른쪽 모양): 추세 파동(1·3·5) 안의 되돌림이 같은 등급 조정(2·4)보다 크면 등급이 뒤바뀐 것
            # 예) 2일짜리 작은 반등을 2파로, 1파·3파 안의 큰 반등을 하위로 셈 → 감점
            inner = lambda x: max((abs(v[j + 1] - v[j]) for j in range(b[x], b[x + 1]) if d * (v[j + 1] - v[j]) < 0), default=0.0)
            cw = lambda x: abs(g(x + 1) - g(x))
            for tw, cx in ((0, 1),) if pos == 1 else ((2, 1), (2, 3)) if pos == 3 else ((4, 3),):
                if inner(tw) > PROP_K * cw(cx):
                    s -= PROP_W
        if SHALLOW_W and sh and not final and pos in (1, 3) and all(b[x] is not None for x in range(pos - 1, pos + 2)):
            # 얕고 짧은 2·4파 = 조정 미완(진짜 2·4파는 더 뒤) → 3·5파 시작을 늦춰 봄: 가격 23.6% 미만이면서 기간도 앞 파동의 20% 미만
            dp = abs(g(pos + 1) - g(pos)) / (abs(g(pos) - g(pos - 1)) or 1e-9)
            tm = (t(pos + 1) - t(pos)) / ((t(pos) - t(pos - 1)) or 1)
            if dp < .236 and tm < .2:
                s -= SHALLOW_W
        if CH_W and not final and pos in (2, 3, 4) and all(b[x] is not None for x in range(pos + 2)):
            if pos == 2:                                     # 3파 목표: 0·2(기본선)와 평행하게 1파 끝을 지나는 상위 궤도선
                e3 = g(1) + (g(2) - g(0)) / ((t(2) - t(0)) or 1) * (t(3) - t(1))
                w3_ = abs(g(3) - g(2)) or 1e-9
                s += CH_W * .5 if -.25 * w3_ <= d * (g(3) - e3) <= .5 * w3_ else 0
            elif pos == 3:                                     # 4파 목표: 1·3파 끝을 잇는 선과 평행하게 2파 끝을 지나는 선
                e4 = g(2) + (g(3) - g(1)) / ((t(3) - t(1)) or 1) * (t(4) - t(2))
                s += CH_W if abs(g(4) - e4) <= .25 * abs(g(3) - g(2)) else 0
            else:                                            # 5파 목표: 2·4파 기준선과 평행하게 3파 끝을 지나는 궤도선(뚫고 넘어감 흔함)
                e5 = g(3) + (g(4) - g(2)) / ((t(4) - t(2)) or 1) * (t(5) - t(3))
                w5_ = abs(g(5) - g(4)) or 1e-9
                s += CH_W if -.3 * w5_ <= d * (g(5) - e5) <= .5 * w5_ else 0
        if VOL_W and vol and not final:                      # 거래량 지침: 3파 거래량이 가장 크고 5파는 줄어듦, 조정은 거래량 감소
            va = lambda x: vol(t(x), t(x + 1)) if b[x] is not None and b[x + 1] is not None else None
            cur, prv = va(pos), va(pos - 1) if pos > 0 else None
            if cur and prv:
                if pos in (1, 3, 6) and cur < prv:
                    s += VOL_W * .5                          # 조정(2·4·B)은 앞 파동보다 거래량 적음
                if pos == 2 and d > 0 and va(0) and cur > va(0):
                    s += VOL_W * .5                          # 상승 3파 거래량 > 1파
                if pos == 4 and d > 0 and va(2) and cur < va(2):
                    s += VOL_W * .5                          # 상승 5파 거래량 < 3파(다이버전스)
        if EXT_W and pos == 5 and not final and all(b[x] is not None for x in range(7)):
            w1, w3, w5 = abs(g(1) - g(0)), abs(g(3) - g(2)), abs(g(5) - g(4))
            if w5 > w3 and w5 > w1:                          # 5파 연장 뒤 A파는 연장 출발점(4파 끝) 근처까지 되돌림
                s += EXT_W if abs(g(6) - g(4)) <= .3 * w5 else 0
        # 추세 파동(1·3·5)은 조정 파동(2·4·A·C)보다 크다: 크기 비례 가감
        r = min(abs(g(pos + 1) - g(pos)) / unit, 4.0)
        if pos in (0, 2, 4):
            s += TREND_W * r
        elif pos in (1, 3, 5, 7):
            s -= TREND_W * r
        return s

    def inner_impulse(j):   # 하위 5개(j~j+5)가 충격파 3대 규칙을 지키는가
        p = v[j:j + 6]
        ld = 1 if p[5] > p[0] else -1
        w1, w3, w5 = abs(p[1] - p[0]), abs(p[3] - p[2]), abs(p[5] - p[4])
        return ld * (p[2] - p[0]) > 0 and ld * (p[3] - p[1]) > 0 and ld * (p[4] - p[1]) > 0 and not (w3 < w1 and w3 < w5)

    def inner_triangle(j):  # 하위 5개가 수평형 삼각형(대칭·역대칭·오름새·내림새)인가
        return tri_shape(v[j:j + 6])

    def sub(pos, m, first, final, j):
        motive = pos in (0, 2, 4, 7) or (pos == 5 and m == 5)
        if first or final:
            return max((SUB_A if pos == 5 else SUB_MOT if motive else SUB_COR).get(m, 0.5), 0.0)
        if motive and m == 5:
            return 3.0 if inner_impulse(j) else 1.0         # 하위 5개가 규칙을 어기면 충격파로 보기 약함
        if not motive and m == 5:
            return 2.0 if inner_triangle(j) else 0.5         # 조정 안의 5개 = 삼각형일 때만
        if not motive and m == 3:
            ba = abs(v[j + 2] - v[j + 1]) / (abs(v[j + 1] - v[j]) or 1e-9)
            if ba > B_HARD:
                return None                                  # B가 A의 161.8% 초과 = 플랫 아님(추세 계속)
            return 3.0 - B_W * max(0.0, ba - B_MAX)          # 138.2% 넘으면 넘은 만큼 감점
        t = SUB_A if pos == 5 else SUB_MOT if motive else SUB_COR
        return t.get(m, 0.5)

    # 노드: (점수, j, pos, d, b(튜플 9), 이전노드)
    beam = {}

    def push(key, node):
        lst = beam.setdefault(key, [])
        lst.append(node)
        lst.sort(key=lambda x: -x[0])
        del lst[K_BEAM:]

    for m in (1, 3, 5, 7, 9, 11):
        k = m
        if k >= n:
            continue
        for d in (1, -1):
            for pos in range(8):
                pv = valid(0, k, pos, d, k == n - 1) if leg_dir(pos, d) == (1 if up[0] else -1) else None
                if pv is None:
                    continue
                if d < 0:
                    pv -= BULL_W
                b = [None] * 9
                b[pos], b[pos + 1] = 0, k
                sc = check(pos, d, b, k == n - 1)
                if sc is None:
                    continue
                sb = sub(pos, m, True, k == n - 1, 0)
                if sb is None:
                    continue
                push((k, pos, d), (sb + sc + pv, k, pos, d, tuple(b), None))
    for j in range(1, n):
        for key in [x for x in beam if x[0] == j]:
            for node in beam[key]:
                score, _, pos, d, b, _ = node
                nxt = [(pos + 1, d, 0.0)] if pos < 7 else [(0, d, 0.0)]
                if pos == 4 and FLIP5:
                    nxt.append((0, -d, -1.0))                # 5파 뒤 상위 등급 전환(반대 방향 새 충격파)
                for rp, rd in ((0, d), (0, -d), (5, d), (5, -d)) if restart else ():  # 규칙대로 끝까지 못 갈 때만: 여기서 새로 세기(감점)
                    if not any(x[0] == rp and x[1] == rd for x in nxt):
                        nxt.append((rp, rd, -RESTART - (BULL_W if rd < 0 < d else 0.0)))
                for m in (1, 3, 5, 7, 9, 11):
                    k = j + m
                    if k >= n:
                        break
                    final = k == n - 1
                    for np_, nd, pen in nxt:
                        pv = valid(j, k, np_, nd, final) if leg_dir(np_, nd) == (1 if up[j] else -1) else None
                        if pv is None:
                            continue
                        nb = list(b) if np_ > 0 else [None] * 9
                        nb[np_], nb[np_ + 1] = j, k
                        sc = check(np_, nd, nb, final)
                        if sc is None:
                            continue
                        sb = sub(np_, m, False, final, j)
                        if sb is None:
                            continue
                        push((k, np_, nd), (score + sb + sc + pen + pv, k, np_, nd, tuple(nb), node))
    ends = [nd for key, lst in beam.items() if key[0] == n - 1 for nd in lst]
    if not ends:
        return []
    best = max(ends, key=lambda x: x[0])
    legs = []
    node = best
    while node:
        _, k, pos, d, b, prev = node
        legs.append((b[pos], k, pos, d))
        node = prev
    return legs[::-1]


def tri_shape(p):
    """6개 꼭지(로그 가격) p0..p5 = a~e 다섯 다리가 수평형 삼각형인가(책 도표 17).
    대칭(수렴: 다리마다 짧아짐) · 역대칭(확산: 다리마다 길어짐) · 오름새/내림새(한쪽 변이 평평, 다른 쪽이 좁혀 옴).
    공통: 다섯 다리가 서로 겹침(e가 a 시작점을 넘지 않음)."""
    L_ = [abs(p[x + 1] - p[x]) for x in range(5)]
    if not L_[0]:
        return False
    if abs(p[5] - p[0]) > L_[0]:
        return False                                         # 겹치지 않음 = 삼각형 아님
    contract = L_[2] < L_[0] and L_[3] < L_[1] and L_[4] < L_[2]
    expand = L_[2] > L_[0] and L_[3] > L_[1] and L_[4] > L_[2]
    flat = TRI_FLAT * L_[0]
    barrier = ((abs(p[3] - p[1]) <= flat and L_[3] < L_[1]) or (abs(p[4] - p[2]) <= flat and L_[2] < L_[0]))
    return contract or (TRI_EXT and (expand or barrier))


def tri(kids):
    """하위 5개 다리가 수평형 삼각형인가(tri_shape, 다리 끝 로그 가격 'pa'·'pb')"""
    return tri_shape([kids[0]['pa']] + [c['pb'] for c in kids])


def imp_ok(kids):
    """하위 5개가 충격파 3대 규칙(2파 < 1파 시작, 3파 최단 아님, 4파 1파 영역 밖)을 지키는가"""
    p = [kids[0]['pa']] + [c['pb'] for c in kids]
    d = 1 if p[5] > p[0] else -1
    q = [kids[0].get('ca', kids[0]['pa'])] + [c.get('cb', c['pb']) for c in kids]
    w = [abs(q[i + 1] - q[i]) for i in range(5)]             # 3파 최단 = 일 종가 기준
    return d * (p[2] - p[0]) > 0 and d * (p[4] - p[1]) > 0 and not (w[2] < w[0] and w[2] < w[4])


def diag_ok(kids):
    """대각 삼각형(끝 = 5·C, 시작 = 1·A 자리, 하위 각 3개): 4파의 1파 영역 침범만 허용 — 2파 < 1파 시작, 3파 > 1파 끝, 3파 최단 아님, 4파는 2파 끝을 넘지 않음"""
    p = [kids[0]['pa']] + [c['pb'] for c in kids]
    d = 1 if p[5] > p[0] else -1
    q = [kids[0].get('ca', kids[0]['pa'])] + [c.get('cb', c['pb']) for c in kids]
    w = [abs(q[i + 1] - q[i]) for i in range(5)]
    return d * (p[2] - p[0]) > 0 and d * (p[3] - p[1]) > 0 and d * (p[4] - p[2]) > 0 and not (w[2] < w[0] and w[2] < w[4])


def _done(us):
    """진행 중 충격 규칙 검사 대상: 마지막(진행 중) 다리가 3·5파면 빼고(아직 1파·3파 끝을 못 넘었을 수 있음), 2·4파면 넣음(이미 넘었으면 위반)"""
    return us if len(us) in (2, 4) else us[:-1]


def live5_ok(us):
    """진행 중 충격의 5번째 묶음: 지금 값이 4파 끝을 되넘지 않음(넘었으면 5파가 아님)"""
    if len(us) < 5:
        return True
    d = 1 if us[0]['pb'] > us[0]['pa'] else -1
    return d * (us[4]['pb'] - us[3]['pb']) > 0


def part_ok(kids, pk=''):
    """진행 중 충격의 앞부분(2~4개)이 규칙을 지키는가: 2파 < 1파 시작, 4파 1파 영역 밖(5·C 자리 대각 삼각형은 2파 끝 위).
    진행 중 마지막 다리는 지금 값이 아니라 그 안 극점(px)으로 검사(예: 진행 중 4파가 이미 1파 영역에 들어갔다 반등)"""
    p = [kids[0]['pa']] + [c['pb'] for c in kids]
    if kids[-1].get('live') and 'px' in kids[-1]:
        p[-1] = kids[-1]['px']
    d = 1 if p[1] > p[0] else -1
    if len(p) > 2 and d * (p[2] - p[0]) <= 0:
        return False
    if len(p) > 3 and d * (p[3] - p[1]) <= 0:
        return False                                         # 3파가 1파 끝을 못 넘음
    if len(p) > 4 and d * (p[4] - (p[2] if pk in '5C' else p[1])) <= 0:
        return False
    return True


MOT_M, COR_M = {1, 5, 9, 13}, {1, 3, 5, 7, 11}   # 하위 파동 수: 충격 = 5(연장 9), 조정 = 3(삼각형 5·복합 7)


def fits(keys, kids, pk=''):
    """하위 파동 수가 붙일 라벨과 맞는가(구조 우선).
    충격 1-5 = 5-3-5-3-5(또는 대각 삼각형 3-3-3-3-3), 지그재그 5-3-5·플랫 3-3-5, 삼각형 3-3-3-3-3."""
    ms = [c['m'] for c in kids]
    if keys[:1] == '1':
        imp = all((m in MOT_M) if k in '135' else (m in COR_M) for k, m in zip(keys, ms))
        diag = (len(keys) == 5 or pk in '5C') and all(m in (1, 3) for m in ms)   # 대각 삼각형(끝 = 5·C 자리, 진행 중 포함)
        return imp or diag
    if keys == 'ABCDE':
        return all(m in (1, 3, 5) for m in ms)               # 삼각형: 각 3개(마지막 e는 작은 삼각형 5개 가능)
    ok = {'A': {1, 3, 5}, 'B': COR_M, 'C': MOT_M, 'X': COR_M}  # 지그재그 5-3-5·플랫 3-3-5·복합 W-X-Y
    return all(m in ok[k] for k, m in zip(keys, ms))


def relabel(parent, child):
    """상위 파동의 종류에 맞춰 그 안의 하위 파동 라벨을 다시 붙임(프랙탈 원칙).
    충격(1·3·5·C, 5개짜리 A) 안 = 1~5, 조정 안 = A·B·C(5개면 삼각형 A~E, 7개면 A·B·C·X·A·B·C)."""
    for P in parent:
        kids = [c for c in child if c['s'] >= P['s'] and c['e'] <= P['e']]
        if not kids:
            continue
        motive = P['k'] in '135C' or (P['k'] == 'A' and P['m'] == 5)
        n = len(kids)
        if n == 1 and P['live']:
            keys = '1' if motive else 'A'                    # 막 시작한 상위 파동의 첫 하위 파동
        elif n == 1:
            keys = P['k']                                    # 하위 등급에서 더 쪼개지지 않음 → 같은 파동
            kids[0]['dup'] = 1                               # 화면: 상위 라벨과 겹치므로 글자 생략
        elif motive and ((n == 5 and imp_ok(kids)) or (P['live'] and n < 5 and part_ok(kids, P['k']))):
            keys = '12345'[:n]
        elif not motive and (n == 3 or (P['live'] and n < 3)):
            keys = 'ABC'[:n]
        elif not motive and n == 5 and tri(kids):
            keys = 'ABCDE'
        elif not motive and n == 7:
            keys = 'ABCXABC'
        else:
            continue                                         # 하위 구조가 원칙과 다르면(연장 등) 하위 등급 자체 해석 유지
        if n > 1 and not fits(keys, kids, P['k']):
            continue                                         # 붙일 라벨과 하위 파동 수가 안 맞으면(예: 3개짜리에 '1') 하위 해석 유지
        for c, k in zip(kids, keys):
            c['k'] = k


def _odd_parts(n, t):
    """n개를 t묶음(각 홀수 개)으로 나누는 모든 방법 — 묶음마다 방향이 번갈아 바뀜"""
    if t == 1:
        if n % 2:
            yield (n,)
        return
    for a in range(1, n - t + 2, 2):
        for rest in _odd_parts(n - a, t - 1):
            yield (a,) + rest


def _beyond(pa, pb, ha, hb, d):
    """꼭지 a 가 b 보다 d 방향(+1 위·−1 아래)으로 더 나갔나 — 종가(로그) 기준, 1% 이내면 장중 극점(ha·hb)으로 가림(TIE_X)"""
    if TIE_X and abs(pa - pb) <= TIE_X and ha is not None and hb is not None and abs(ha - hb) > TIE_X / 2:   # 장중도 0.5% 이내면 종가로
        return d * (ha - hb) > 0
    return d * (pa - pb) > 1e-12


def _fine_units(C, s, e, up, th, must=()):
    """봉 s~e 한 파동(방향 up, 끝 = 극점) 안을 종가 지그재그(문턱 th)로 나눈 단위 다리 — 못 나누면 None.
    must = 반드시 꼭지로 넣을 봉(사용자 고정점): 그 봉이 든 다리를 극점·반대 극점으로 쪼갬"""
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
    for b in must:
        if b in pts or not s < b < e:
            continue
        k = next(q for q in range(len(pts) - 1) if pts[q] < b < pts[q + 1])
        a, z = pts[k], pts[k + 1]
        lo = C[b] <= min(C[b - 1], C[b + 1])               # 고정점 = 저점(아니면 고점)
        seg_up = C[z] > C[a]
        if seg_up == lo:                                     # 다리 방향과 반대 꼭지: 앞쪽에 반대 극점 넣기(저점 a→고점 h→저점 b→고점 z)
            if b - a < 2:
                return None
            h = (max if lo else min)(range(a + 1, b), key=lambda x: C[x])
            pts[k + 1:k + 1] = [h, b]
        else:                                                # 같은 종류: 뒤쪽에 반대 극점(고점 a→저점 b→고점 h→저점 z)
            if z - b < 2:
                return None
            h = (max if lo else min)(range(b + 1, z), key=lambda x: C[x])
            pts[k + 1:k + 1] = [b, h]
    return [{'s': a, 'e': b, 'k': '', 'up': C[b] > C[a], 'pa': math.log(C[a]), 'pb': math.log(C[b]), 'ca': math.log(C[a]), 'cb': math.log(C[b]),
             'm': 1, 'live': False} for a, b in zip(pts, pts[1:])]


def _merge(units, sizes):
    out, i = [], 0
    for z in sizes:
        g = units[i:i + z]
        i += z
        out.append({'s': g[0]['s'], 'e': g[-1]['e'], 'k': '', 'up': g[0]['up'], 'pa': g[0]['pa'], 'pb': g[-1]['pb'], 'ca': g[0].get('ca', g[0]['pa']), 'cb': g[-1].get('cb', g[-1]['pb']),
                    'sz': abs(g[-1]['pb'] - g[0]['pa']), 'm': z, 'live': g[-1]['live']})
        if 'hx' in g[-1]:
            out[-1]['hx'] = g[-1]['hx']
        if g[-1]['live']:
            out[-1]['px'] = (max if g[0]['up'] else min)([x.get('px', x['pb']) for x in g])   # 진행 중 묶음 안 극점
    return out


def _ext_plan(units, sizes, keys):
    """묶음 크기(sizes)대로 나눈 하위 다리들에 붙일 라벨: 1개 묶음 = 그 묶음 라벨, 여러 개 묶음 = 연장 안의 한 단계 아래 파동
    (충격 묶음 5개 = 1~5, 조정 묶음 3개 = A·B·C, 5개 삼각형 = A~E, 7개 = A·B·C·X·A·B·C). 원칙대로 못 붙이면 None."""
    plan, i = [], 0
    for z, gk in zip(sizes, keys):
        sub = units[i:i + z]
        i += z
        if z == 1:
            plan.append((sub, gk, None))
            continue
        gm = gk in '135C' or (gk == 'A' and z == 5)
        if gm and z == 5 and imp_ok(sub):
            ks = '12345'
        elif not gm and z == 3:
            ks = 'ABC'
        elif not gm and z == 5 and tri(sub):
            ks = 'ABCDE'
        elif not gm and z == 7:
            ks = 'ABCXABC'
        else:
            return None
        if EXT_FIT and not fits(ks, sub, gk):
            return None
        plan.append((sub, ks, gk))
    return plan


def _span_ok(units, sizes, keys, live=False):
    """합친 묶음이 구간 극점을 지키는가: 묶음 끝 = 그 구간 극점(넘는 하위 꼭지 없음), 충격(1·3·5·C) 묶음은 시작도 극점,
    조정 묶음은 시작을 넘는 폭이 묶음 크기의 38.2% 이내(확장 플랫 허용 폭)"""
    i = 0
    for t, (z, k) in enumerate(zip(sizes, keys)):
        g = units[i:i + z]
        i += z
        if z == 1:
            continue
        a, b = g[0]['pa'], g[-1]['pb']
        d = 1 if g[0]['up'] else -1
        ps = [x['pb'] for x in g[:-1]]
        if live and t == len(sizes) - 1:
            if d * (b - a) <= 0:
                return False                                 # 진행 중 마지막 묶음: 지금 되돌림 중이어도 되지만 시작은 안 넘음
            b = max(ps + [b], key=lambda x: d * x)
            ps = [x for x in ps if x != b]
        if any(d * (p - b) > 1e-12 for p in ps):
            return False
        lim = 0 if k in '135C' else .382 * abs(b - a)
        if any(d * (a - p) > lim + 1e-12 for p in ps):
            return False
    return True


def _best_split(units, motive, pk, ext=False):
    """units(하위 다리)를 원칙대로 묶음: 충격 = 5개(3대 규칙·5-3-5-3-5), 조정 = 3개(지그재그 5-3-5·플랫 3-3-5, B ≤ A 161.8%).
    규칙을 지키는 묶음 중 구조(fits)·실무 비율이 가장 잘 맞는 것, 없으면 None."""
    t = 5 if motive else 3
    n = len(units)
    if n < t or (n - t) % 2 or n > 41:
        return None
    best, bs = None, None
    for sizes in _odd_parts(n, t):
        if ext and _ext_plan(units, sizes, '12345' if motive else 'ABC') is None:
            continue                                         # 연장 표기: 묶음 안 하위 다리도 원칙대로 라벨이 붙어야 함
        if not _span_ok(units, sizes, '12345' if motive else 'ABC'):
            continue                                         # 합친 묶음 = 구간 극점(끝은 극점, 충격 묶음은 시작도)
        g = _merge(units, sizes)
        p = [g[0]['pa']] + [x['pb'] for x in g]
        w = [abs(p[i + 1] - p[i]) for i in range(t)]
        if motive:
            if not imp_ok(g):
                continue
            keys = '12345'
            sc = (w[2] >= w[0]) * .5 + (.236 <= w[1] / (w[0] or 1e-9) <= .786) * .5 + (.236 <= w[3] / (w[2] or 1e-9) <= .618) * .5
            for c in (1, 3):                                 # 얕고 짧은 2·4파 = 조정 미완 가능(SHALLOW_W)
                tm = (g[c]['e'] - g[c]['s']) / ((g[c - 1]['e'] - g[c - 1]['s']) or 1)
                if w[c] / (w[c - 1] or 1e-9) < .236 and tm < .2:
                    sc -= SHALLOW_W
        else:
            if w[1] > B_HARD * w[0]:
                continue
            keys = 'ABC'
            sc = (.618 <= w[2] / (w[0] or 1e-9) <= 1.618) * .5
        sc += 2.0 * fits(keys, g, pk)
        sc -= .1 * max(sizes)                                # 한 묶음에 몰리지 않게(연장은 허용하되 균형 선호)
        if bs is None or sc > bs:
            best, bs = g, sc
    if best:
        for x, k in zip(best, keys):
            x['k'] = k
    return best


def regroup(parent, mid, low=None):
    """프랙탈 원칙 보강(책: 홀수 파동 = 5개, 짝수 파동 = 3개): 상위 파동 안의 하위 파동 수가 원칙과 다르면
    ① 하위가 너무 많으면(예: 연장으로 9개) 하위 다리를 5개(3개)로 묶고, ② 너무 적으면(1·3개) 한 단계 더 아래 다리로 다시 묶음.
    mid 목록을 제자리에서 바꿈. 진행 중 상위 파동은 건드리지 않음."""
    for P in parent:
        if P['live']:
            continue
        motive = P['k'] in '135C' or (P['k'] == 'A' and P['m'] == 5)
        kids = [c for c in mid if c['s'] >= P['s'] and c['e'] <= P['e']]
        n = len(kids)
        if not kids or kids[0]['s'] != P['s'] or kids[-1]['e'] != P['e']:
            continue                                         # 경계가 안 맞으면(자료 시작 등) 그대로
        if (motive and n == 5 and imp_ok(kids)) or (not motive and (n == 3 or n == 7 or (n == 5 and tri(kids)))):
            continue                                         # 이미 원칙대로
        t = 5 if motive else 3
        new = None
        if n > t:
            new = _best_split(kids, motive, P['k'])
        if new is None and low:
            lk = [c for c in low if c['s'] >= P['s'] and c['e'] <= P['e']]
            if lk and lk[0]['s'] == P['s'] and lk[-1]['e'] == P['e'] and len(lk) > n:
                new = _best_split(lk, motive, P['k'])
        if new is None:
            continue
        i = mid.index(kids[0])
        mid[i:i + n] = new


def extlabel(parent, mid):
    """연장 표기(주봉): 상위 파동 안 하위 다리가 원칙(충격 5·조정 3)보다 많으면, 다리를 합치지 않고(실제 전환점 보존)
    원칙대로 묶었을 때 여러 다리로 된 묶음(연장 파동)의 다리에 한 단계 아래 라벨을 붙임 — 예) ① 안 9개 = (1)·(2)·[(3)-1~5]·(4)·(5).
    다리에 'xg'(속한 연장 파동 라벨) 추가, 'k' = 연장 안 라벨."""
    for P in parent:
        if P['live']:
            continue
        motive = P['k'] in '135C' or (P['k'] == 'A' and P['m'] == 5)
        kids = [c for c in mid if c['s'] >= P['s'] and c['e'] <= P['e']]
        n, t = len(kids), (5 if motive else 3)
        if n <= t or kids[0]['s'] != P['s'] or kids[-1]['e'] != P['e']:
            continue
        if not motive and ''.join(c['k'] for c in kids) in ('ABCXABC', 'ABCDE'):
            continue                                         # 복합 조정·삼각형으로 이미 라벨이 붙음
        g = _best_split(kids, motive, P['k'], ext=True)
        if not g:
            continue
        plan = _ext_plan(kids, [x['m'] for x in g], [x['k'] for x in g])
        for sub, ks, gk in plan:
            for c, k in zip(sub, ks):
                c['k'] = k
                if gk:
                    c['xg'] = gk


def _groups(kids):
    """연장 표기(xg)로 묶인 하위 다리를 한 파동으로 합쳐 (라벨, 파동) 목록으로"""
    out, run = [], []
    for c in kids + [None]:
        if c is not None and c.get('xg') and run and run[-1].get('xg') == c['xg']:
            run.append(c)
            continue
        if run:
            g = _merge(run, [len(run)])[0] if len(run) > 1 else run[0]
            out.append((run[0]['xg'] if len(run) > 1 or run[0].get('xg') else run[0]['k'], g))
        run = [c] if c is not None else []
    return out


def valid(P, kids):
    """불변 원칙 검사: 상위 파동 안 하위 라벨이 1(A)부터 순서대로이고, 충격이면 3대 규칙(진행 중이면 앞부분 규칙)을 지키는가"""
    motive = P['k'] in '135C' or (P['k'] == 'A' and P['m'] == 5)
    gs = _groups(kids)
    ks, us = ''.join(k for k, _ in gs), [u for _, u in gs]
    if len(gs) == 1:
        return ks in ('1', 'A') if P['live'] else ks == P['k']
    if P['live']:
        if motive:
            return '12345'.startswith(ks) and part_ok(_done(us)[:4], P['k']) and live5_ok(us)
        return any(p.startswith(ks) for p in ('ABC', 'ABCDE', 'ABCXABC'))
    if motive:
        return ks == '12345' and (imp_ok(us) or (P['k'] in '15AC' and all(u['m'] in (1, 3) for u in us) and diag_ok(us)))
    return ks in ('ABC', 'ABCDE', 'ABCXABC')


def _best_partial(units, motive, pk, minbars=0):
    """진행 중 상위 파동: 하위 다리를 앞부분 규칙(part_ok)을 지키는 1~5(A~C) 묶음으로 — 전환점을 많이 남기는 묶음 우선"""
    n, t = len(units), (5 if motive else 3)
    best, bs = None, None
    for tt in range(min(n, t), 0, -1):
        for sizes in _odd_parts(n, tt) if n <= 41 else ():
            if not _span_ok(units, sizes, ('12345' if motive else 'ABC')[:tt], live=units[-1]['live']):
                continue
            g = _merge(units, sizes)
            if minbars and any(x['e'] - x['s'] < minbars for x in g[:-1]):
                continue                                     # 등급 기간 하한(끝난 묶음)
            p = [g[0]['pa']] + [x['pb'] for x in g]
            w = [abs(p[i + 1] - p[i]) for i in range(tt)]
            if motive:
                if tt > 1 and not (part_ok(_done(g)[:4], pk) and live5_ok(g)):
                    continue
                keys = '12345'[:tt]
            else:
                if tt > 1 and w[1] > B_HARD * w[0]:
                    continue
                keys = 'ABC'[:tt]
            sc = tt + 2.0 * fits(keys, g, pk) - .1 * max(sizes)
            if motive:                                       # 끝난 2·4파가 앞 파동 기간의 20% 미만 = 시간상 조정 부족(예: 6주 하락 뒤 1주 반등을 2파로 보지 않음)
                for c in (1, 3):
                    if c < tt - 1 and (g[c]['e'] - g[c]['s']) < PART_TM * (g[c - 1]['e'] - g[c - 1]['s']):
                        sc -= PART_TW
            if bs is None or sc > bs:
                best, bs = (g, keys), sc
    if best:
        for x, k in zip(*best):
            x['k'] = k
        return best[0]
    return None


def subdivide(parent, child, units):
    """상위 파동이 하위 등급에서 안 쪼개졌을 때(하위 1개 = 같은 파동) 지그재그 다리로 다시 나눔:
    충격 = 5개(3대 규칙·구간 극점), 조정 = 3개, 진행 중 = 앞부분 규칙 묶음. 원칙대로 못 나누면 그대로(같은 파동)."""
    for P in parent:
        kids = [c for c in child if c['s'] >= P['s'] and c['e'] <= P['e']]
        if len(kids) != 1 or kids[0]['s'] != P['s']:
            continue
        us = [dict(u) for u in units if u['s'] >= P['s'] and u['e'] <= P['e']]
        if P['live'] and us and units[-1]['e'] > P['e']:
            us += [dict(u) for u in units if u['s'] >= us[-1]['e'] and u['e'] > P['e']][:1]
        if len(us) < 3 or us[0]['s'] != P['s'] or (not P['live'] and us[-1]['e'] != P['e']):
            continue
        motive = P['k'] in '135C' or (P['k'] == 'A' and P['m'] == 5)
        new = _best_partial(us, motive, P['k']) if P['live'] else _best_split(us, motive, P['k'])
        if not new or len(new) < 2 or not valid(P, new):
            continue
        if P['live']:
            new[-1]['e'] = kids[0]['e']                      # 진행 중 끝 = 하위 등급 진행 중 끝과 맞춤
        i = child.index(kids[0])
        child[i:i + 1] = new


def vis_abc(par, mid, low, trailing=True):
    """화면 등급 원칙(마이너: 1~5 → A·B·C, 조정은 그것이 되돌리는 충격과 같은 등급, 주식 장기 추세 = 상승):
    마이너 5파로 끝난 상승 상위 파동 X 뒤의 하락 조정 R(상위 1~3개, 다음 상승 충격 '1' 전까지 또는 자료 끝까지)이
    마이너에서 A·B·C 로 읽히지 않으면(예: 하락 1~5 → 상승 A·B·C) 다시 묶음:
    R 이 3개(또는 자료 끝 1~3개) = 각각을 마이너 A·B·C 하나로 올리고 그 안 마이너 다리는 마이뉴트로 내림,
    R 이 1개(끝남) = 그 안 마이너 다리를 A·B·C 로 묶음(_best_split). 전환점은 그대로.
    mid·low 를 제자리에서 바꾸고, 상위 행을 합칠 목록 [(X 위치, R 개수)]를 뒤에서부터 돌려줌."""
    kids = lambda P: [c for c in mid if c['s'] >= P['s'] and c['e'] <= P['e']]
    done = []
    for jx in range(len(par) - 2, -1, -1):
        X = par[jx]
        kx = kids(X)
        if X['live'] or not X['up'] or not kx or kx[-1]['e'] != X['e'] or kx[-1]['k'] != '5' or kx[-1].get('hide') or not kx[-1]['up']:
            continue                                         # 마이너 5파로 끝난 상승 충격만
        rest = par[jx + 1:done[-1][0] + 1] if done else par[jx + 1:]   # 뒤에서 이미 본 상승 충격 X 앞까지
        R = rest if trailing and not done and len(rest) <= 3 else None   # 자료 끝까지 이어지는 조정(진행 중 포함)
        for r in (1, 3):
            if R is None and len(rest) > r and rest[r]['up']:
                nk = kids(rest[r])
                if nk and nk[0]['s'] == rest[r]['s'] and nk[0]['k'] == '1':
                    R = rest[:r]                             # 조정 뒤 새 상승 충격 1파
        if not R:
            continue
        ks = [kids(P) for P in R]
        if any(not k or k[0]['s'] != P['s'] or (k[-1]['e'] != P['e'] and not P['live']) for k, P in zip(ks, R)):
            continue
        flat = [c for k in ks for c in k]
        if ''.join(c['k'] for c in flat) == 'ABC'[:len(flat)] or all(len(k) == 1 and k[0]['k'] == 'ABC'[t] for t, k in enumerate(ks)):
            continue                                         # 이미 A·B·C
        if len(R) == 1:                                      # 상위 조정 1개 = 그 안 마이너 다리를 A·B·C 로 묶음(진행 중이면 앞부분)
            cp = [dict(c, k='') for c in flat]
            new = _best_partial(cp, False, 'A') if R[0]['live'] else _best_split(cp, False, 'A')
            if not new or (len(new) == len(flat) and ''.join(c['k'] for c in new) != 'ABC'[:len(new)]):
                continue
            if R[0]['live']:
                new[-1]['e'] = flat[-1]['e']
        elif any(P['e'] - P['s'] > X['e'] - X['s'] for P in R):
            continue                                         # 조정 마디 하나가 앞 충격 전체보다 길면 등급이 다름
        else:
            new = [{'s': P['s'], 'e': k[-1]['e'] if P['live'] else P['e'], 'k': 'ABC'[t], 'up': P['up'], 'pa': k[0]['pa'], 'pb': k[-1]['pb'],
                    'ca': k[0].get('ca', k[0]['pa']), 'cb': k[-1].get('cb', k[-1]['pb']), 'm': len(k), 'live': P['live']} for t, (P, k) in enumerate(zip(R, ks))]
            if len(new) > 1 and abs(new[1]['pb'] - new[1]['pa']) > B_HARD * abs(new[0]['pb'] - new[0]['pa']):
                continue                                     # B가 A의 161.8% 초과 = 조정 아님
        olds = [dict(c) for c in flat]
        for c in olds:
            for f in ('dup', 'hide', 'xg'):
                c.pop(f, None)
        i0 = mid.index(flat[0])
        mid[i0:i0 + len(flat)] = new
        if low is not None:
            j0 = next((i for i, c in enumerate(low) if c['s'] >= R[0]['s']), len(low))
            j1 = next((i for i, c in enumerate(low) if c['s'] >= flat[-1]['e'] and i >= j0), len(low)) if not R[-1]['live'] else len(low)
            low[j0:j1] = olds
            relabel(new, low)
            if ENFORCE:
                enforce(new, low)
        done.append((jx, len(R)))
    return done


TAIL_FLOOR = (.25, .4)          # 끝 구간 다시 세기: 앞 충격 마이너 파동 크기(중앙값) 대비 25% 미만 = 이 등급 아님, 40% 미만 감점(등급 비례)
TAIL_CYCLE = 0.0               # 다시 센 구간 안에서 1~5 를 끝내고 A·B·C 로 넘어가는 감점(상승파는 연장·지연으로 유연하게, 사용자 11/29)
TAIL_INT_FLOOR = (15, 30, 5)   # 인터미디에이트 등급으로 셀 때: 끝난 파동 15거래일↑, 새 진행 파동 30거래일↑(또는 큰 움직임), 프라이머리 안을 나눌 때 하한 5거래일
TAIL_PRIM_T = 80               # 다시 센 파동 기간 중앙값이 80거래일(약 4개월)↑ = 프라이머리 기간 → 그 안 한 단계 아래를 인터미디에이트로
TAIL_INT_T = 0                 # 다시 센 파동 기간 중앙값이 40거래일(약 2개월)↑ = 인터미디에이트 등급 → 그 안을 마이너로 나눔
TAIL_RETR = (.236, .382)       # 새 반대 방향 파동 = 직전 파동 38.2% 이상 되돌림(23.6% 이상은 직전 파동 하위 구조 완성 때만)
TAIL_MAXG = 121                # 한 파동에 묶을 단위 다리 최대 수(계산 속도)
TAIL_FULL = True               # 창의 최고점 앞 최저점부터 끝까지 한 번에 다시 셈(주봉 해석에 끌려 날마다 흔들리지 않게)
TAIL_TFLOOR = 1                # 마이너 = 1일~1주(사용자 11/30, 마이뉴트 = 하루 미만 → 일봉에선 안 셈): 끝난 마이너 파동 하한 1거래일
TAIL_CORR_END = True           # 진행 중 상위 조정 안 하위 A·B·C 뒤 새 1파 인정 → 상위 조정도 끝(사용자 12/5)
SUB_VALID = True                # 하위 라벨이 3대 규칙·극점을 어기면 위 등급과 같은 파동(dup)으로(사용자 12/7 전체 재검증)
TAIL_WXY = True                 # 인터미디에이트 한 파동 안 마이너 A·B·C 의 A·C 가 둘 다 a·b·c 면 W·X·Y(콤보, 사용자 12/7)
TAIL_LIVE_FIRST = True          # 프라이머리 기간 모드: 안 나뉜 진행 중 파동의 인터미디에이트 라벨 = 첫 하위((1)·(A))
ORDER_FIX = True                # 마지막 순서 검사: 프라이머리 안 인터미디에이트가 (1)·(A)부터가 아니면 자리 순서대로(3대 규칙 지킬 때만)
EXT_ANCHOR = True               # 다시 세기 상위 해석: 창 최고 종가 = 5파 끝·그 뒤 최저 종가 = C파 끝 고정(사용자 12/7 극점 원칙)
SNAP_EXT = True                 # 일봉 창 안 프라이머리·사이클 경계 = 그 구간 일 종가 극점(아래 등급 경계로 옮김, 사용자 12/7 극점 원칙)
FINE_SUB = True                 # 끝난 마이너 충격 안 단위 다리가 5개 미만이면 그 구간만 촘촘한 종가 지그재그로 다시 나눔(시점별 일관성)
C_EXT_LOW = True                # ② 끝 극점(사용자 12/12 슈피겐코리아 채택 — 사전 기준 미충족·지표 중립, 표시 품질 목적의 사용자 판단): 다시 센 상위 ②(조정) 끝보다 뒤 ③ 안에 더 나간 종가가 있으면 ② 끝(C)을 그 꼭지까지 연장


def _c_ext_low(inter, U):
    """다시 센 상위 파동 묶음에서 ② 끝을 그 조정의 극점으로: 뒤 파동 안 같은 종류 꼭지(하락 ② = 저점) 중 ② 끝보다 더 나간 것(순수 일 종가)이
    있으면 가장 극단 꼭지까지 ② 를 늘리고 뒤 파동은 거기서 시작. ② 가 ① 시작을 넘거나 ③ 이 1·3·5 중 최단(일 종가)이 되면 그대로 둠"""
    out = list(inter)
    for t in range(len(out) - 1):
        g, h = out[t], out[t + 1]
        if g['k'] != '2' or g['live']:
            continue
        d = 1 if g['up'] else -1
        cand = [j for j, u in enumerate(U) if u['s'] >= h['s'] and u['e'] < h['e'] and u['up'] == g['up']]
        best = None
        for j in cand:
            u = U[j]
            ref = U[best] if best is not None else None
            if d * (u['pb'] - (ref or g)['pb']) > 1e-12:     # 지시대로 순수 일 종가(TIE_X 장중 동률 가림 안 씀)
                best = j
        if best is None:
            continue
        i0 = next((j for j, u in enumerate(U) if u['s'] == g['s']), None)
        i1 = next((j for j, u in enumerate(U) if u['e'] == h['e']), None)
        if i0 is None or i1 is None or not (i0 <= best < i1):
            continue
        g2 = dict(_merge(U[i0:best + 1], [best + 1 - i0])[0], k=g['k'])
        h2 = dict(_merge(U[best + 1:i1 + 1], [i1 - best])[0], k=h['k'])
        for key in ('disp',):
            if key in h:
                h2[key] = h[key]
        if t >= 1 and out[t - 1]['k'] == '1' and d * (g2['pb'] - out[t - 1]['pa']) >= 0:
            continue                                         # ② 가 ① 시작을 넘음 = 3대 규칙 위반 → 그대로
        if h['k'] == '3' and not h['live'] and t >= 1 and out[t - 1]['k'] == '1' and t + 3 < len(out) and out[t + 3]['k'] == '5' and not out[t + 3]['live']:
            l1 = abs(out[t - 1]['cb'] - out[t - 1]['ca']); l3 = abs(h2['cb'] - h2['ca']); l5 = abs(out[t + 3]['cb'] - out[t + 3]['ca'])
            if l3 < l1 and l3 < l5:
                continue                                     # ③ 최단 → 그대로
        out[t], out[t + 1] = g2, h2
    return out
DEG_SHIFT = True                # 등급 기간표(사용자 12/7: 마이너 1일~수일·인터미디에이트 1주~수주·프라이머리 수개월·사이클 수년)에 맞춰 한 단계 올림 —
                                # 주봉 첫 등급(중앙값 약 4.5개월) = 프라이머리·주봉 프라이머리(약 1.5년) = 사이클(주봉 사이클은 안 내보냄),
                                # 일봉 다시 세기 = 프라이머리(창 전체 다시 센 파동) → 인터미디에이트(그 안 한 묶음) → 마이너(그 안 한 묶음). 계산 안 등급 이름은 그대로, 내보낼 때 바꿈
SHIFT_OUT = {'사이클': None, '프라이머리': '사이클', '인터미디에이트': '프라이머리', '마이너': '인터미디에이트', '마이뉴트': '마이너'}
SHIFT_IN = {'프라이머리': '인터미디에이트', '인터미디에이트': '마이너', '마이너': '마이뉴트'}
TAIL_MID_FLOOR = 3              # DEG_SHIFT: 다시 센 프라이머리 안 인터미디에이트 끝난 파동 하한(거래일)
TIE_X = 0.01                    # 종가 차이 1% 이내 두 꼭지 = 거의 같음 → 장중 고가·저가(꼭지 ±3봉)로 가림(사용자 12/7 레인보우로보틱스 5/13 종가 87.8만 < 2/26 88만, 장중 97.9만 > 93.4만 = 5월이 최고점)
TAIL_C5 = True                  # 상승장 조정의 끝난 C(하락) 안 = 하위 1~5 먼저(원칙 5파), 안 되면 A·B·C(사용자 12/7 레인보우로보틱스)
TAIL_A5 = True                  # 조정의 끝난 A(하락)도 하위 1~5 먼저(지그재그 5-3-5) — A·B·C(3파) 는 뒤 B 가 A 를 90%↑ 되돌린 플랫일 때만(사용자 12/10 원칙 그림)
EXT_SIG = True                  # 연장 표기 판정(사용자 12/10): 긴 파동 안 움직임이 작으면(되돌림 38.2% 미만·안 상승이 같은 묶음 다른 충격파보다 작음) 한 파동으로 합침,
                                # 크면 같은 등급 다음 파동으로 펼쳐(9마디) 상위 파동 하나에 1·3·5 연장으로 담되 3대 규칙 + 연장 파동이 가장 긴 것만, 안 되면 합침
FLAT_B = .9                     # 플랫: B 가 A 를 90% 이상 되돌림(일반 가격)
TAIL_LIVE_T = 3                # 새로 시작한 진행 중 마이너 파동: 3거래일 미만이면 앞 충격 마이너 파동만큼(ref) 움직여야 인정


def _parse_tail(U, ref, si0=0, tfloor=None, live_t=None, single=False, cuts=(), relax=False, pin=(), ban=()):
    """끝 구간 다시 세기(사용자 원칙 11/29): 마지막 상승 5파 고점 T 뒤 단위 다리 U(첫 다리 = 하락)를
    문법 A·B·C → 1~5 → A·B·C … 로 나눔. 규칙을 지키는 해석 중 가장 세밀한(파동 수가 많은) 것을 고르고,
    규칙이 깨지면(예: 새 1·2파가 1파 시작 아래로 무너짐) 자연히 더 큰 A·B·C 로 다시 셈.
    규칙: 충격 2파 > 1파 시작·3파 > 1파 끝·4파 > 1파 끝·3파 최단 아님, B ≤ A의 161.8%, 끝난 충격 뒤 조정은 그 충격 시작 아래로 못 감.
    파동 끝 = 구간 극점, 충격·A·C 시작 = 반대 극점(B·2·4 는 38.2% 넘침 허용). 반환 [(i, j, 라벨)] (U[i:j] = 한 파동) 또는 None."""
    n = len(U)
    p = [U[0]['pa']] + [u['pb'] for u in U]
    hx = [None] + [u.get('hx') for u in U]                  # 꼭지 장중 극점(종가 1% 이내 동률 가림)
    pinl = {j: k for j, k in pin if 0 < j <= n}             # 사용자 고정점(12/1): 피벗 j 에서 파동이 끝나야 함(k = 그 파동 라벨, None = 경계만)
    if pinl:
        cuts = tuple(sorted(set(cuts) | {j for j in pinl if j < n}))
    ban = {j for j in ban if 0 < j < n and j not in pinl}   # 사용자 제거점(12/2): 피벗 j 에서 이 등급 파동이 끝나면 안 됨(앞뒤가 한 파동으로 합쳐지게)
    if ban:
        cuts = tuple(c for c in cuts if c not in ban)
    SEQ = 'ABC12345'
    DN = set('AC24')
    lo1, lo2 = TAIL_FLOOR
    tfloor = TAIL_TFLOOR if tfloor is None else tfloor
    live_t = TAIL_LIVE_T if live_t is None else live_t

    def wave_ok(i, j, k):
        d = -1 if k in DN else 1
        if d * (p[j] - p[i]) <= 0:
            return False
        inner = p[i + 1:j]
        if any(_beyond(p[x], p[j], hx[x], hx[j], d) for x in range(i + 1, j)):
            return False
        over = max([abs(p[x] - p[i]) for x in range(i + 1, j) if _beyond(p[x], p[i], hx[x], hx[i], -d)] + [0.0])
        lim = .382 * abs(p[j] - p[i]) if k == 'B' else 0.0  # 2·4파 안에서 앞 파동 끝을 넘으면 앞 파동이 연장된 것(확장 플랫은 B만)
        return over <= lim + 1e-12

    # 노드: (점수, i, si, 경계 목록[(i, j, k)])
    beam = {(0, si0): [(0.0, [])]}
    dn0 = not U[0]['up']
    lastlive = bool(U[-1].get('live', True))                 # 끝난 상위 파동 안을 나눌 때는 마지막 파동도 끝난 파동
    cl = U[-1].get('now', p[n])                              # 오늘 종가(로그)
    fitc = {}

    def fit5(i, j, kk):                                      # 충격 파동 안 단위 다리가 1~5(1·5 자리는 대각 삼각형 포함)로 나뉘는가 — 캐시
        key = (i, j, kk in '15')
        if key not in fitc:
            us = [dict(u) for u in U[i:j]]
            if len(us) > 15:
                us = _coarsen(us, 11)                        # 긴 파동은 큰 꺾임만 남겨 검사(계산 속도)
            fitc[key] = j - i == 1 or ((j - i) % 2 == 1 and j - i >= 5 and _sig_split(us, True, '5' if kk in '15' else '3') is not None)
        return fitc[key]
    tb = lambda x: U[x - 1]['e'] if x else U[0]['s']         # 피벗 x 의 봉 번호(궤도선용)
    best = None
    for i in range(n):
        for si in range(8):
            for sc, path in beam.get((i, si), []):
                k = SEQ[si]
                if (k in DN) != ((i % 2 == 0) == dn0):
                    continue                                 # 단위 다리는 번갈아 → 파동 방향과 시작 피벗이 맞아야 함
                d_ = -1 if k in DN else 1
                js = list(range(i + 1, min(n, i + TAIL_MAXG) + 1))
                if js[-1] != n:
                    js.append(n)                             # 진행 중 마지막 파동은 길이 한도 없이(오래 이어지는 연장)
                for j in js:
                    if cuts and any(i < c < j for c in cuts):
                        continue                             # 하위 등급이 끝낸 경계(하위 5파·C파 완료)를 가로지르는 파동 불가
                    if pinl.get(j) and pinl[j] != k:
                        continue
                    if j in ban:
                        continue                             # 고정점에서 끝나는 파동 = 사용자가 정한 라벨
                    jj = j                                   # 규칙에 쓸 파동 끝 피벗
                    if j == n and lastlive:
                        # 진행 중 파동: 끝 = 지금까지 극점(그 뒤 되돌림 중이어도 됨), 되돌림은 이 파동 시작을 안 넘음
                        jj = max(range(i + 1, n + 1), key=lambda x: (d_ * p[x], x))
                        for x in range(i + 1, n + 1):          # 종가 1% 이내 꼭지는 장중 극점으로 가림(TIE_X)
                            if x != jj and _beyond(p[x], p[jj], hx[x], hx[jj], d_):
                                jj = x
                        if (jj - i) % 2 == 0 or d_ * (p[n] - p[i]) <= 0 or not wave_ok(i, jj, k):
                            continue
                        if any(d_ * (p[x] - p[i]) < 0 for x in range(jj + 1, n + 1)):
                            continue                         # 극점 뒤 되돌림이 이 파동 시작을 넘었으면 이 파동은 이미 끝난 것
                    elif (j - i) % 2 == 0 or not wave_ok(i, j, k):
                        continue
                    w = abs(p[jj] - p[i])
                    live = j == n and lastlive
                    s2 = sc + 1.0 + w                        # 파동 수(세밀한 해석) + 크기 합(가장 큰 꺾임을 경계로)
                    if single:
                        sh = (U[j - 1]['e'] - U[i]['s']) / ((U[-1]['e'] - U[0]['s']) or 1)
                        s2 -= 3.0 * max(0.0, sh - .4)           # 한 묶음 안 파동 기간 비례(한 파동이 묶음의 40% 넘게 길면 감점)
                    pw = i in pinl or j in pinl              # 고정점에 붙은 파동: 사용자가 정한 경계 → 크기·기간 하한·새 파동 인정 조건 면제(3대 규칙은 그대로)
                    if (w < lo1 * ref or U[j - 1]['e'] - U[i]['s'] < tfloor) and not live and not pw:
                        continue                             # 등급 비례: 앞 충격의 마이너 파동보다 너무 작은 파동은 이 등급이 아님
                    s2 -= .5 if w < lo2 * ref and not live else 0.0
                    deep = bool(path) and (w >= TAIL_RETR[1] * abs(p[path[-1][1]] - p[path[-1][0]]) or i in cuts)
                    if live and path and not deep and not pw:
                        # 새로 시작한 진행 중 파동은 합리적인 움직임이 나와야 인정(직전 파동 38.2% 이상 되돌렸으면 기간과 관계없이 인정)(사용자 11/29) — 아니면 앞 파동이 계속(연장):
                        # 크기·기간 하한 + 오늘 종가가 앞 파동 안 마지막 되돌림 극점을 넘음(예: 5파 안 iv 저점 아래, C파 안 iv 고점 위)
                        if w < lo1 * ref or (U[n - 1]['e'] - U[i]['s'] < live_t and w < ref):
                            continue                         # 마이너 = 수주: 2주 미만이면 앞 파동만큼 크게 움직여야 새 파동
                        pi_, pj_ = path[-1][0], path[-1][1]
                        cnt = [x for x in range(pi_, pj_) if U[x]['up'] != U[pi_]['up']]
                        if cnt:
                            dprev = 1 if U[pi_]['up'] else -1
                            conf = cl if jj == j else U[jj - 1].get('cb', p[jj])   # 되돌림 중이면 극점 날 종가로 확인
                            if dprev * (conf - U[cnt[-1]]['pb']) >= 0:
                                continue
                    if path:
                        # 피보나치 되돌림(사용자 11/29): 직전 파동 폭의 38.2% 이상 되돌려야 반대 방향 새 파동 — 23.6~38.2% 는 직전 파동의
                        # 하위 구조가 완성됐을 때만(충격 = 하위 1~5, 조정 = 하위 3개↑), 그보다 얕으면 직전 파동의 연장
                        pi_, pj_, pk_ = path[-1]
                        rr = w / (abs(p[pj_] - p[pi_]) or 1e-9)
                        if i not in cuts and rr < (TAIL_RETR[1] if not (single or relax) else .146):   # 이미 완성된 상위 파동 안 나누기 = 얕은 되돌림도 하위 2·4파(강한 추세)
                            done_ = (pj_ - pi_ >= 5 and fit5(pi_, pj_, pk_)) if pk_ in '135AC' else pj_ - pi_ >= 3
                            if not (single or relax) and (rr < TAIL_RETR[0] or not done_):
                                continue
                    # 같은 묶음(A·B·C 또는 1~5) 안 경계
                    blk = []
                    for x in reversed(path):                 # 같은 묶음(A·B·C 또는 1~5)의 앞 파동들
                        if (x[2] in 'ABC') != (k in 'ABC') or (k in 'ABC' and 'ABC'.index(x[2]) >= 'ABC'.index(k)) \
                                or (k not in 'ABC' and '12345'.index(x[2]) >= '12345'.index(k)):
                            break
                        blk.insert(0, x)
                    g = {kk: (a, b) for a, b, kk in blk}
                    if k in 'BC' and 'A' not in g or k in '2345' and '1' not in g:
                        continue
                    if k == 'B':
                        a0, a1 = g['A']
                        r = w / (abs(p[a1] - p[a0]) or 1e-9)
                        if r > B_HARD:
                            continue
                        s2 -= B_W * max(0.0, r - B_MAX) / 10
                    if k == 'C':
                        a0, a1 = g['A']
                        r = w / (abs(p[a1] - p[a0]) or 1e-9)
                        if not live:
                            s2 -= .3 if r > 2.618 or r < .382 else 0.0
                            if not _beyond(p[jj], p[a1], hx[jj], hx[a1], -1):
                                continue                     # C파는 그 조정의 최저점(A파 끝을 넘어야 함)
                    if k in '2345':
                        s1 = g['1'][0]
                        if p[jj] <= p[s1] and k == '2':
                            continue                         # 2파가 1파 시작 아래
                    if k == '3' and p[jj] <= p[g['1'][1]] and not live:
                        continue                             # 3파가 1파 끝을 못 넘음
                    if k == '4':
                        if p[jj] <= p[g['1'][1]]:
                            continue                         # 4파가 1파 영역 침범
                    if k == '5' and not live:
                        w1 = abs(p[g['1'][1]] - p[g['1'][0]])
                        w3 = abs(p[g['3'][1]] - p[g['3'][0]])
                        if w3 < w1 and w3 < w:
                            continue                         # 3파 최단
                        if not _beyond(p[jj], p[g['3'][1]], hx[jj], hx[g['3'][1]], 1):
                            continue                         # 5파는 그 충격의 최고점(3파 끝을 넘어야 함)
                    if k in '135' and not live and not fit5(i, j, k):
                        s2 -= .8                             # 충격(1·3·5) 안이 1~5 로 안 나뉨 — 하위 라벨을 못 붙임
                    if k in DN or k == 'B':
                        # 끝난 충격(1~5) 뒤 조정은 그 충격 시작 아래로 못 감(다음 등급의 2파 규칙)
                        last5 = None
                        for t in range(len(path) - 1, -1, -1):
                            if path[t][2] == '5':
                                last5 = t
                                break
                            if path[t][2] in '1234':
                                break
                        if last5 is not None and last5 >= 4 and ''.join(x[2] for x in path[last5 - 4:last5 + 1]) == '12345' \
                                and all(x[2] in 'ABC' for x in path[last5 + 1:]) and p[jj] <= p[path[last5 - 4][0]] \
                                and last5 - 4 > 0:                   # 기준점에서 시작한 첫 충격은 상위 역할을 모르므로 제외
                            continue
                    if CH_W and not live and k in '345' and all(x in g for x in '12' if k != '5') and (k != '5' or all(x in g for x in '234')):
                        # 궤도선(책 46~52쪽): 3파 목표 = 1파 끝 지나는 0·2 기본선 평행선, 4파 = 2파 끝 지나는 1·3 평행선, 5파 = 3파 끝 지나는 2·4 평행선
                        line = {'3': (g['1'][0], g['2'][1], g['1'][1]), '4': (g['1'][1], g.get('3', (0, 0))[1], g['2'][1]),
                                '5': (g['2'][1], g.get('4', (0, 0))[1], g.get('3', (0, 0))[1])}[k]
                        a_, b_, c_ = line
                        if b_ > a_:
                            sl = (p[b_] - p[a_]) / ((tb(b_) - tb(a_)) or 1)
                            tgt = p[c_] + sl * (tb(jj) - tb(c_))
                            s2 += CH_W * .6 if abs(p[jj] - tgt) <= .25 * w else 0.0
                    if k in 'ABC':
                        # 끝난 충격(1~5) 뒤 조정: B 는 5파 끝을 못 넘음(넘으면 5파 연장), C 까지 끝나면 충격의 23.6% 이상 되돌림(아니면 충격 안 작은 쉼 = 연장)
                        q = len(path) - len(blk) - 1
                        if q >= 4 and path[q][2] == '5' and ''.join(x[2] for x in path[q - 4:q + 1]) == '12345':
                            top, bot = p[path[q][1]], p[path[q - 4][0]]
                            dd = 1 if top > bot else -1
                            if k == 'B' and dd * (p[jj] - top) > 0:
                                continue
                            if k == 'A':
                                s2 -= TAIL_CYCLE             # 상승 중 5파 완료 + 조정보다 연장(확장) 해석 우선 — 조정이 깊고 길어야 새 순환
                            if k == 'C' and not live and (dd * (top - p[jj]) < .236 * abs(top - bot)
                                                          or tb(jj) - tb(path[q][1]) < .15 * (tb(path[q][1]) - tb(path[q - 4][0]))):
                                continue                     # 가격 23.6%·기간 15% 미만 조정 = 충격 안 쉼(연장)
                    if single and j == n and not live and k != SEQ[(si0 + 4) % 8 if si0 == 3 else 2]:
                        continue                             # 한 묶음만 셀 때: 끝난 파동은 5(C)로 끝나야 함
                    np_ = path + [(i, j, k)]
                    if j == n:
                        if best is None or s2 > best[0]:
                            best = (s2, np_)
                        continue
                    if single and k == ('5' if si0 == 3 else 'C'):
                        continue                             # 한 묶음(1~5 또는 A·B·C) 밖으로는 안 넘어감
                    lst = beam.setdefault((j, (si + 1) % 8), [])
                    lst.append((s2, np_))
                    lst.sort(key=lambda x: -x[0])
                    del lst[6:]
    return best[1] if best else None


def _coarsen(us, maxn=21):
    """번갈아 이어진 다리 목록에서 가장 작은 되돌림부터 합쳐(앞 다리 + 작은 되돌림 + 뒤 다리 → 한 다리, 극점 유지) maxn 개 이하로 — 시작·끝·홀짝 유지"""
    us = [dict(u) for u in us]
    while len(us) > maxn:
        best = None
        for k in range(1, len(us) - 1):
            a, b, c = us[k - 1], us[k], us[k + 1]
            d = 1 if a['up'] else -1
            if d * (c['pb'] - a['pb']) > 0 and d * (b['pb'] - a['pa']) > 0:
                sz = abs(b['pb'] - b['pa'])
                if best is None or sz < best[0]:
                    best = (sz, k)
        if best is None:
            break
        k = best[1]
        us[k - 1:k + 2] = _merge(us[k - 1:k + 2], [3])
    return us

def _cut_top(par, low, units=None):
    """진행 중 상승 상위 파동 L 안 최고점 T 뒤 하락이 L 시작~T 의 61.8% 이상을 되돌렸고, 시작~T 하위(마이뉴트) 다리가 1~5 충격으로 나뉘면
    T 를 5파 끝으로 봄(12345 → ABC). 반환: (T 에서 끝난 X, 마이너 1~5 묶음) 또는 None"""
    L = par[-1] if par else None
    if not L or not L['live'] or not L['up']:
        return None
    ks = [c for c in low if c['s'] >= L['s'] and c['e'] <= L['e']]
    if len(ks) < 5 and units:
        ks = [dict(u) for u in units if u['s'] >= L['s']]   # 하위 다리가 너무 적으면 지그재그 다리
    ups = [i for i, c in enumerate(ks) if c['up'] and not c['live']]
    if not ks or not ups or ks[0]['s'] != L['s']:
        return None
    t = max(ups, key=lambda i: ks[i]['pb'])
    after = ks[t + 1:]
    if not after:
        return None
    lo_ = min([c.get('px', c['pb']) for c in after if not c['up']] + [c['pa'] for c in after if c['up']])
    top, base = ks[t]['pb'], ks[0]['pa']
    if (top - lo_) < .618 * (top - base):
        return None
    us = [dict(c, k='') for c in ks[:t + 1]]
    if len(us) > 21:
        us = _coarsen(us)
    g = _sig_split(us, True, '5') if len(us) >= 5 else None
    if not g:
        return None
    for x in g:
        x['live'] = False
    X = dict(L, e=ks[t]['e'], live=False, cut=True, pb=top)
    return X, g


def _tail_up(par, mid, low, units, kids):
    """상승 구간 다시 세기(사용자 11/29: 상승파는 오늘 종가에 따라 연장·지연을 유연하게): 마지막으로 끝난 하락 상위 파동 D(조정) 끝이
    그 뒤 최저점이고 마지막 상승 5파 고점보다 뒤면, D 끝부터 문법 1~5 → A·B·C … 로 다시 셈(_parse_tail, 궤도선·연장 규칙).
    반환: (D 위치, 묶음, D) / False(해당 없음 — 기존 경로) / None"""
    uj = next((j for j in range(len(par) - 2, -1, -1) if not par[j]['live'] and par[j]['up'] and (lambda k: k and k[-1]['e'] == par[j]['e'] and k[-1]['k'] == '5')(kids(par[j]))), -1)
    dj = None
    for j in range(len(par) - 2, uj, -1):
        D = par[j]
        if D['live'] or D['up']:
            continue
        lo_ = min([u['pb'] for u in units if u['s'] >= D['e'] and not u['up']] + [9e9])
        st = next((u for u in units if u['e'] == D['e']), None)
        if st and lo_ > st['pb']:
            dj = j
        break
    if dj is None:
        return False
    D = par[dj]
    U = [dict(u, k='') for u in units if u['s'] >= D['e']]
    if not U or U[0]['s'] != D['e'] or not U[0]['up']:
        return False
    ms = [c for c in mid if c['e'] <= D['e'] and not c.get('hide')]
    ref = statistics.median(abs(c['pb'] - c['pa']) for c in ms[-8:]) if ms else .05
    path = _parse_tail(U, ref, si0=3)
    if not path:
        return False
    new = []
    for i, j, k in path:
        g = _merge(U[i:j], [j - i])[0]
        g['k'] = k
        new.append(g)
    i0 = next((i for i, c in enumerate(mid) if c['e'] > D['e']), len(mid))
    mid[i0:] = new
    if low is not None:
        j0 = next((i for i, c in enumerate(low) if c['s'] >= D['e']), len(low))
        sub = []
        for g in new:
            sub += _label_kids(g, [dict(u) for u in U if u['s'] >= g['s'] and u['e'] <= g['e']])
        low[j0:] = sub
    blocks, run = [], []
    for g in new:
        if run and g['k'] in 'A1':
            blocks.append((run, 'cor' if run[0]['k'] == 'A' else 'imp'))
            run = []
        run.append(g)
    blocks.append((run, 'cor' if run[0]['k'] == 'A' else 'imp'))
    return dj, blocks, dict(D, anchor='low')


def _five(Cl, s, e):
    """C파 = 5파(지그재그 5-3-5·플랫 3-3-5 공통, 트레이딩뷰 엘리엇 원칙 — 사용자 12/5): 일 종가 s..e 가 충격 5파로 나뉘는가.
    1·3파 끝 = 국소 극점, 3대 규칙(2파 < 1파 시작 100% 미만 되돌림 · 3파 > 1파 끝 · 3파 최단 아님 · 4파 1파 영역 밖), 5파 끝 = 구간 극점. 자료 없으면 검사 안 함"""
    if Cl is None:
        return True
    seg = Cl[s:e + 1]
    n = len(seg)
    if n < 6:
        return False
    d = 1 if seg[-1] > seg[0] else -1
    v = [d * math.log(x) for x in seg]
    if v[-1] < max(v):
        return False
    hi = [i for i in range(1, n - 1) if v[i] >= v[i - 1] and v[i] > v[i + 1]]
    lo = [i for i in range(1, n - 1) if v[i] <= v[i - 1] and v[i] < v[i + 1]]
    for a in hi:
        if v[a] <= v[0]:
            continue
        for b in lo:
            if b <= a or v[b] <= v[0]:
                continue
            for c in hi:
                if c <= b or v[c] <= v[a]:
                    continue
                for f in lo:
                    if f <= c or v[f] <= v[a]:
                        continue
                    w1, w3, w5 = v[a] - v[0], v[c] - v[b], v[-1] - v[f]
                    if not (w3 < w1 and w3 < w5):
                        return True
    return False


def _three(Cl, s, e):
    """콤보(W-X-Y)의 Y = 조정 3파(a·b·c): 일 종가 s..e 안 반대 움직임(b)이 있고 b 가 a 시작을 넘지 않으며 끝 = 구간 극점(c 가 a 끝을 넘음)"""
    if Cl is None:
        return True
    seg = Cl[s:e + 1]
    n = len(seg)
    if n < 4:
        return False
    d = 1 if seg[-1] > seg[0] else -1
    v = [d * x for x in seg]
    if v[-1] < max(v):
        return False
    for a in range(1, n - 2):
        if v[a] <= v[0] or not (v[a] >= v[a - 1] and v[a] > v[a + 1]):
            continue
        b = min(range(a + 1, n - 1), key=lambda i: v[i])
        if v[b] > v[0] and v[-1] > v[a]:
            return True
    return False


def _corr_kind(Cl, s, e):
    """완성된 조정의 마지막 마디(C) 구조: 5파 = 지그재그·플랫 'ABC', 3파 = 콤보 'WXY', 둘 다 아님 = None(미완성) — 트레이딩뷰 엘리엇 원칙(사용자 12/5)"""
    return 'ABC' if _five(Cl, s, e) else ('WXY' if _three(Cl, s, e) else None)


def _tail_full(par, mid, low, units, bear=False, pins=(), closes=None):
    """창 전체 기준 다시 세기: 기준점 L0 = 일봉 창 최고점 앞 최저점(가격으로만 정해 날마다 안 흔들림), L0 부터 끝까지
    문법 1~5 → A·B·C … 를 규칙을 지키는 가장 세밀한 해석으로(_parse_tail). 반환: (기준 상위 위치, 묶음, 기준 파동) 또는 None.
    bear = 긴 사이클이 하락장(사이클 하락 충격): 하위도 하락장 문법(하락 1~5, 반등 A·B·C) — 가격을 뒤집어 같은 규칙으로 셈(사용자 11/29)"""
    if not units:
        return None
    units0 = units
    if bear:
        units = [dict(u, up=not u['up'], pa=-u['pa'], pb=-u['pb'], ca=-u.get('ca', u['pa']), cb=-u.get('cb', u['pb']),
                      **({'now': -u['now']} if 'now' in u else {}), **({'px': -u['px']} if 'px' in u else {}),
                      **({'hx': -u['hx']} if u.get('hx') is not None else {})) for u in units]
    top = max(range(len(units)), key=lambda i: units[i]['pb'] if units[i]['up'] else -9e9)
    dn = [i for i in range(len(units) - 1) if not units[i]['up']]
    cands = []
    m = min(dn, key=lambda i: units[i]['pb']) if dn else None
    pools = ([i for i in dn if i < top], dn)
    if m is not None and m > top:                            # 창 최저점이 최고점 뒤: 그 뒤 반등이 그 앞 하락보다 크면 새 상승 순환 = 최저점부터
        hi_after = max([u['pb'] for u in units[m + 1:] if u['up']] + [units[m]['pb']])
        if hi_after - units[m]['pb'] >= .5 * (units[top]['pb'] - units[m]['pb']):
            pools = (dn, [i for i in dn if i < top])
    for pool in pools:                                       # ① 최고점 앞 최저점 ② 창 최저점(끝 다리 제외) — 앞에서부터 규칙대로 셀 수 있는 첫 기준
        if pool:
            l0 = min(pool, key=lambda i: units[i]['pb'])
            if l0 not in cands:
                cands.append(l0)
    ms = [c for c in mid if not c.get('hide')]
    ref = statistics.median(abs(c['pb'] - c['pa']) for c in ms) if ms else .05
    path = None
    for l0 in cands:
        L0 = units[l0]['e']
        U = [dict(u, k='') for u in units if u['s'] >= L0]
        if len(U) < 2 or not U[0]['up']:
            continue
        path = _parse_tail(U, ref, si0=3)
        if path:
            break
    if not path and top < len(units) - 1:
        # 기준점에서 1~5 로 못 셈(뒤에서 기준점 아래로 무너짐 등) = 창 최고점이 더 큰 순환의 끝 → 최고점부터 A·B·C … 로 셈
        L0 = units[top]['e']
        U = [dict(u, k='') for u in units if u['s'] >= L0]
        if len(U) >= 2 and not U[0]['up']:
            path = _parse_tail(U, ref, si0=0)
    if not path:
        return None
    U = [dict(u, k='') for u in units0 if u['s'] >= L0]     # 묶음·하위 라벨은 원래 가격으로

    def _pix(Ux, deg, s=None, e=None, lab=True):           # 고정점(봉 번호) → Ux 피벗 번호. lab=False = 경계만
        m = {u['e']: j + 1 for j, u in enumerate(Ux)}
        return tuple((m[b], (k or None) if lab else None) for b, g, k in pins
                     if g == deg and b in m and k != '-' and (s is None or s < b < e))

    def _bx(Ux, deg, s=None, e=None):                      # 사용자 제거점 → Ux 피벗 번호
        m = {u['e']: j + 1 for j, u in enumerate(Ux)}
        return tuple(m[b] for b, g, k in pins if (g == deg or (g, deg) in (('마이너', '마이너-'), ('마이뉴트', '마이뉴트-'))) and k == '-' and b in m and (s is None or s < b < e))   # 마이너 제거점 = 연장 표기 경계도 없앰

    def _pt(Ux, ref_, deg, s=None, e=None, **kw):          # 고정점 있으면 라벨까지 → 경계만 → 없이 순서로 셈(제거점은 계속 지킴 → 안 되면 무시)
        bx = _bx(Ux, deg, s, e) if pins else ()
        for pv in ((_pix(Ux, deg, s, e), _pix(Ux, deg, s, e, False), ()) if pins else ()):
            if pv or bx:
                r = _parse_tail(Ux, ref_, pin=pv, ban=bx, **kw)
                if r:
                    return r
        return _parse_tail(Ux, ref_, **kw)
    new = []
    for i, j, k in path:
        g = _merge(U[i:j], [j - i])[0]
        g['k'] = k
        new.append(g)
    inter = None
    fin = [g for g in new if not g['live']] or new
    if statistics.median(g['e'] - g['s'] for g in fin) >= TAIL_INT_T:
        Ui = [dict(u, k='') for u in units if u['s'] >= L0]  # 인터미디에이트 기간(수개월)에 맞춘 하한으로 다시 셈
        # 중첩 원칙: 마이너 단계에서 끝난 5파(→A)·C파(→1) 경계 = 인터미디에이트 경계(하위 완성이 상위 한 파동을 정리)
        cuts = tuple(path[t][1] for t in range(len(path) - 1) if (path[t][2], path[t + 1][2]) in (('5', 'A'), ('C', '1')))
        rfin = statistics.median(abs(g['pb'] - g['pa']) for g in fin)
        pi = None
        if EXT_ANCHOR:
            # 극점 기준(사용자 12/7 '최고점이 5파이고 최저점은 C파 — 새 고점·저점이 나오면 가장 정합한 해석으로 보완'): 창 최고 종가 = 5파 끝,
            # 그 뒤 최저 종가 = C파 끝(뒤에 반대 움직임이 있을 때) → 고정점으로 셈, 안 되면 경계만, 그래도 안 되면 극점 없이(차트 패턴에 따른 유연성)
            nU = len(Ui)
            jH = max(range(1, nU + 1), key=lambda j: (Ui[j - 1]['pb'] if Ui[j - 1]['up'] else -9e9, -j))
            for j in range(1, nU + 1):                       # 종가 1% 이내 꼭지는 장중 고가로 가림(TIE_X)
                if Ui[j - 1]['up'] and j != jH and _beyond(Ui[j - 1]['pb'], Ui[jH - 1]['pb'], Ui[j - 1].get('hx'), Ui[jH - 1].get('hx'), 1):
                    jH = j
            anc = []
            if jH < nU:
                anc.append((jH, '5'))
                dnj = [j for j in range(jH + 1, nU + 1) if not Ui[j - 1]['up']]
                if dnj:
                    jL = min(dnj, key=lambda j: (Ui[j - 1]['pb'], j))
                    for j in dnj:
                        if j != jL and _beyond(Ui[j - 1]['pb'], Ui[jL - 1]['pb'], Ui[j - 1].get('hx'), Ui[jL - 1].get('hx'), -1):
                            jL = j
                    if jL < nU:
                        anc.append((jL, 'C'))
            for pv in ((tuple(anc), tuple((j, None) for j, _ in anc)) if anc else ()):
                for cx in ((cuts, ()) if cuts else ((),)):
                    pi = _parse_tail(Ui, rfin, si0=3, tfloor=TAIL_INT_FLOOR[0], live_t=TAIL_INT_FLOOR[1], cuts=cx, pin=pv)
                    if pi:
                        break
                if pi:
                    break
        if not pi:
            pi = _parse_tail(Ui, rfin, si0=3, tfloor=TAIL_INT_FLOOR[0], live_t=TAIL_INT_FLOOR[1], cuts=cuts)
        if not pi and cuts:
            pi = _parse_tail(Ui, rfin, si0=3, tfloor=TAIL_INT_FLOOR[0], live_t=TAIL_INT_FLOOR[1], cuts=cuts[-1:])
        fin0 = [Ui[j - 1]['e'] - Ui[i]['s'] for i, j, _ in (pi or []) if not (j == len(Ui) and Ui[-1].get('live', True))]
        prim = bool(TAIL_PRIM_T and fin0 and statistics.median(fin0) >= TAIL_PRIM_T)
        if pins and not prim and (_pix(Ui, '인터미디에이트') or _bx(Ui, '인터미디에이트')):   # 사용자 고정점·제거점(인터미디에이트): 그대로 다시 셈
            for cx in ((cuts, cuts[-1:], ()) if cuts else ((),)):
                pp = _pt(Ui, rfin, '인터미디에이트', si0=3, tfloor=TAIL_INT_FLOOR[0], live_t=TAIL_INT_FLOOR[1], cuts=cx)
                if pp and (not _pix(Ui, '인터미디에이트') or {j for j, _ in _pix(Ui, '인터미디에이트')} & {j for _, j, _ in pp}) \
                        and not set(_bx(Ui, '인터미디에이트')) & {j for _, j, _ in pp}:
                    pi = pp
                    break
        if pi:
            new = []
            for i, j, k in pi:
                g = _merge(U[i:j], [j - i])[0]
                g['k'] = k
                new.append(g)
        # 등급 = 기간(사용자 11/29: 인터미디에이트 수개월·마이너 수주·마이뉴트 수일): 다시 센 파동이 수개월이면 인터미디에이트,
        # 그 안을 다시 1~5·A·B·C 로 나눠 마이너(되돌림 비율도 마이너끼리), 그 안 단위 다리 = 마이뉴트
        inter, minor = new, []
        gL = inter[-1]
        if gL['live'] and (gL['k'] in '135') != bear and len(inter) >= 1 and not any(gL['s'] < b for b, g_, _ in pins if g_ == '인터미디에이트'):
            # 진행 중 상위 충격 안 하위 5파가 끝나고 38.2%↑ 되돌림(A)이 시작됐으면 = 상위 파동도 거기서 끝(중첩 원칙)
            kuL = [dict(u, k='') for u in units if u['s'] >= gL['s']]
            if len(kuL) >= 6 and kuL[0]['up']:
                sp = _parse_tail(kuL, statistics.median(abs(x['pb'] - x['pa']) for x in kuL) * 1.5, si0=3, relax=True)
                if sp and len(sp) >= 6 and [x[2] for x in sp[-6:]] == list('12345A'):
                    e5 = kuL[sp[-2][1] - 1]['e']
                    g1 = _merge([u for u in U if gL['s'] <= u['s'] and u['e'] <= e5], [len([u for u in U if gL['s'] <= u['s'] and u['e'] <= e5])])[0]
                    g1.update(k=gL['k'], live=False)
                    rest = [u for u in U if u['s'] >= e5]
                    g2 = _merge(rest, [len(rest)])[0]
                    nk = {'1': '2', '3': '4', '5': 'A'}.get(gL['k'])
                    if nk is None:                           # 방어(사용자 12/11): 하락장 문법에서 진행 중 상위 'B' 등 매핑 밖 라벨 → 이 꼬리 다시 나누기만 건너뜀(065680 2026-02-02 KeyError)
                        sys.stderr.write(f"[elliott 경고] _tail_full: 진행 중 상위 라벨 {gL['k']!r} 매핑 없음 — 끝 구간 다시 나누기 건너뜀\n")
                    else:
                        g2['k'] = nk
                        inter = inter[:-1] + [g1, g2]
                elif TAIL_CORR_END and sp:
                    # 하위 1~5 뒤 A·B·C 까지 끝나고 새 1파(뒤는 숫자만)가 인정됐으면 = 상위 충격 5파 끝 → 하위 A·B·C = 상위 조정, 새 1파 = 다음 상위 파동
                    # (사용자 12/5 전력기기 섹터: KBI메탈 등 −50% A·B·C 뒤 반등을 상위 (5) 안 '3' 으로 세던 것)
                    ls = ''.join(x[2] for x in sp)
                    q = ls.rfind('12345ABC1')
                    if q >= 0 and ls[q + 9:].isdigit() or (q >= 0 and q + 9 == len(ls)):
                        e5 = kuL[sp[q + 4][1] - 1]['e']
                        eC = kuL[sp[q + 7][1] - 1]['e']
                        pre = [u for u in U if gL['s'] <= u['s'] and u['e'] <= e5]
                        cor = [u for u in U if e5 <= u['s'] and u['e'] <= eC]
                        rest = [u for u in U if u['s'] >= eC]
                        g1 = _merge(pre, [len(pre)])[0]
                        g1.update(k=gL['k'], live=False)
                        lowC = min(u['pb'] for u in cor if not u['up'])
                        ok = {'1': lowC > gL['pa'], '3': len(inter) < 3 or inter[-3]['k'] != '1' or lowC > inter[-3]['pb'],
                              '5': abs(math.exp(g1['pb']) - math.exp(lowC)) >= TAIL_RETR[1] * abs(math.exp(g1['pb']) - math.exp(g1['pa']))}[gL['k']]
                        ck = _corr_kind(closes, kuL[sp[q + 7][0]]['s'], eC)   # C파 = 5파(지그재그·플랫) 또는 3파(콤보 W-X-Y)
                        ok = ok and bool(ck)
                        if ok and pre and cor and rest:
                            if gL['k'] == '5':                   # 상위 조정 = A·B·C 각각
                                gs = []
                                for t in range(3):
                                    i2, j2, k2 = sp[q + 5 + t]
                                    seg = [u for u in U if kuL[i2]['s'] <= u['s'] and u['e'] <= kuL[j2 - 1]['e']]
                                    x = _merge(seg, [len(seg)])[0]
                                    x.update(k=k2, live=False, disp=ck['ABC'.index(k2)])
                                    gs.append(x)
                            else:                                # 상위 2·4파 한 개(안 = 하위 A·B·C)
                                x = _merge(cor, [len(cor)])[0]
                                x.update(k={'1': '2', '3': '4'}[gL['k']], live=False)
                                gs = [x]
                            g2 = _merge(rest, [len(rest)])[0]
                            g2['k'] = {'1': '3', '3': '5', '5': '1'}[gL['k']]
                            inter = inter[:-1] + [g1] + gs + [g2]
        gL = inter[-1]
        if TAIL_CORR_END and gL['live'] and (gL['k'] in 'AC24') != bear and not any(gL['s'] < b for b, g_, _ in pins if g_ == '인터미디에이트'):
            # 진행 중 상위 조정 안 하위 A·B·C 가 끝나고(C = A 끝을 넘은 조정 최저점 + 일 종가로 5파(지그재그·플랫) 또는 3파(콤보 W-X-Y의 Y), _corr_kind, 사용자 12/5 '원칙 준용') 새 1파가 합리적으로 시작됐으면(C 의 38.2%↑ 되돌림 또는
            # C 안 마지막 되돌림 극점을 종가로 넘음 — _parse_tail 새 파동 인정 조건) = 상위 조정도 거기서 끝(중첩 원칙, 사용자 12/5 두산에너빌리티 11/25)
            kuL = [dict(u, k='') for u in units if u['s'] >= gL['s']]
            if len(kuL) >= 6 and not kuL[0]['up']:
                # 새 1파 뒤 2·3… 으로 더 나뉘었어도(숫자만) 같은 판정. C 구조(_corr_kind)가 안 맞으면 C 끝(= 새 1파 시작)은 두고
                # 그 앞 조정만 한 묶음 A·B·C 로 다시 나눠 검사(12/6 에이치브이엠: 전체로 세면 A 를 C 안 3파 끝까지 늘려 C = 이틀 한 다리(미완성),
                # 조정만 다시 나누면 A·B·C(C 안 5파) 완성)
                # 프라이머리 기간 모드(다시 센 파동 = 프라이머리)는 끝 4개 = A·B·C·1 그대로만(넓히면 프라이머리 ②·④ 를 몇 주 반등으로 끝냄 → 주봉과 어긋남 증가)
                fi_ = [g for g in inter if not g['live']]
                wide = not (TAIL_PRIM_T and fi_ and statistics.median(g['e'] - g['s'] for g in fi_) >= TAIL_PRIM_T)
                rf = statistics.median(abs(x['pb'] - x['pa']) for x in kuL) * 1.5
                sp = _parse_tail(kuL, rf, si0=0, relax=True)
                ls = ''.join(x[2] for x in sp) if sp else ''
                q = ls.rfind('ABC1')
                rsp = False
                if q >= 0 and not (q + 4 == len(ls) or wide and ls[q + 4:].isdigit()):
                    q = -1
                if q >= 0 and wide and not _corr_kind(closes, kuL[sp[q + 2][0]]['s'], kuL[sp[q + 2][1] - 1]['e']):
                    jc = sp[q + 2][1]
                    s2 = _parse_tail(kuL[:jc], rf, si0=0, single=True) if q == 0 else None
                    if s2 and ''.join(x[2] for x in s2) == 'ABC' and _corr_kind(closes, kuL[s2[2][0]]['s'], kuL[jc - 1]['e']):
                        sp = s2 + sp[3:]
                        rsp = True
                    else:
                        q = -1
                if q >= 0 and not wide and not _corr_kind(closes, kuL[sp[q + 2][0]]['s'], kuL[sp[q + 2][1] - 1]['e']):
                    q = -1
                if q >= 0:                                   # 같은 등급 규칙(12/6 재검증): C 는 A 끝을 넘고, 2 는 1 시작·4 는 1 끝을 침범 못 함
                    pE = next(u['pb'] for u in U if u['e'] == kuL[sp[q + 2][1] - 1]['e'])
                    d = 1 if gL['up'] else -1
                    kk = [g['k'] for g in inter]
                    # 새 상위 파동 인정(피보나치 되돌림, 12/6 재검증 — 넓힌 판정만, 끝 4개 = A·B·C·1 그대로는 기존대로): 반등이 상위 조정 폭의 38.2%↑, 또는 23.6%↑ + 끝난 인터미디에이트 하한(15거래일) 경과
                    eC_ = kuL[sp[q + 2][1] - 1]['e']
                    rb = max(d_ * -(u['pb'] - pE) for u in U if u['s'] >= eC_ for d_ in (d,)) if any(u['s'] >= eC_ for u in U) else 0.0
                    rr_ = rb / (abs(pE - gL['pa']) or 1e-9)
                    ext_ = any(d * (u['pb'] - pE) > 1e-12 for u in U if gL['s'] <= u['s'] and u['e'] <= eC_)   # 조정 끝 = 그 조정의 극점이어야
                    if ext_ or (ls[q + 4:] or rsp) and not (rr_ >= TAIL_RETR[1] or rr_ >= TAIL_RETR[0] and U[-1]['e'] - eC_ >= TAIL_INT_FLOOR[0]):
                        q = -1
                        kk = []
                    trunc = gL['k'] == 'C' and kk[-3:-1] == ['A', 'B'] and d * (pE - inter[-3]['pb']) <= 0
                    if trunc and len(kk) >= 4 and kk[-4] == '5':
                        # C 가 A 끝을 못 넘음(절단 불인정) = A 에서 조정이 이미 끝남(A 안이 하위 A·B·C 로 완성일 때) → B·C = 새 1·2, 반등 = 3(12/6 에이치브이엠)
                        gA = inter[-3]
                        kuA = [dict(u, k='') for u in units if gA['s'] <= u['s'] and u['e'] <= gA['e']]
                        sA = _parse_tail(kuA, statistics.median(abs(x['pb'] - x['pa']) for x in kuA) * 1.5, si0=0, single=True) if len(kuA) >= 3 and not kuA[0]['up'] else None
                        if sA and ''.join(x[2] for x in sA) == 'ABC' and (ckA := _corr_kind(closes, kuA[sA[2][0]]['s'], gA['e'])) \
                                and abs(kuA[sA[1][1] - 1]['pb'] - kuA[sA[0][1] - 1]['pb']) >= TAIL_RETR[0] * abs(kuA[sA[0][1] - 1]['pb'] - kuA[0]['pa']) \
                                and all(kuA[j2 - 1]['e'] - kuA[i2]['s'] >= TAIL_INT_FLOOR[0] for i2, j2, _ in sA):   # 상위로 올릴 하위 = 인터미디에이트 기간 하한
                            gsA = []
                            for i2, j2, k2 in sA:
                                seg = [u for u in U if kuA[i2]['s'] <= u['s'] and u['e'] <= kuA[j2 - 1]['e']]
                                x = _merge(seg, [len(seg)])[0]
                                x.update(k=k2, live=False, disp=ckA['ABC'.index(k2)])
                                gsA.append(x)
                            e5 = kuL[sp[q + 2][1] - 1]['e']
                            pre = [u for u in U if gL['s'] <= u['s'] and u['e'] <= e5]
                            rest = [u for u in U if u['s'] >= e5]
                            if pre and rest:
                                g2_ = _merge(pre, [len(pre)])[0]
                                g2_.update(k='2', live=False)
                                g3_ = _merge(rest, [len(rest)])[0]
                                g3_['k'] = '3'
                                inter = inter[:-3] + gsA + [dict(inter[-2], k='1', disp='1'), g2_, g3_]
                                trunc = 'done'
                    if trunc is True:
                        # A 가 완성 조정이 아니면(하위 B 23.6% 미만 등) = C 가 아니라 아직 B 진행(확장 B 안 하위 a·b·c, 지금 반등 = B 의 c)
                        seg = [u for u in U if u['s'] >= inter[-2]['s']]
                        xb = _merge(seg, [len(seg)])[0]
                        xb.update(k='B', live=True)
                        inter = inter[:-2] + [xb]
                    if trunc or gL['k'] == '2' and kk[-2:-1] == ['1'] and d * (pE - inter[-2]['pa']) >= 0 \
                            or gL['k'] == '4' and kk[-4:-1] == ['1', '2', '3'] and d * (pE - inter[-4]['pb']) >= 0:
                        q = -1
                if q >= 0:
                    e5 = kuL[sp[q + 2][1] - 1]['e']
                    pre = [u for u in U if gL['s'] <= u['s'] and u['e'] <= e5]
                    g1 = _merge(pre, [len(pre)])[0]
                    g1.update(k=gL['k'], live=False)
                    rest = [u for u in U if u['s'] >= e5]
                    g2 = _merge(rest, [len(rest)])[0]
                    g2['k'] = {'A': 'B', 'C': '1', '2': '3', '4': '5'}[gL['k']]
                    inter = inter[:-1] + [g1, g2]
        if TAIL_CORR_END and not bear and len(inter) >= 3 and [g['k'] for g in inter[-3:]] == list('5AB') and inter[-1]['live'] and not inter[-2]['live'] \
                and not any(inter[-2]['s'] < b for b, g_, _ in pins if g_ == '인터미디에이트'):
            # 끝난 상위 충격(1~5) 뒤 끝난 A 가 그 충격의 38.2%↑ 되돌림(deep)이고 안이 하위 A·B·C 로 완성(되돌림 = 일반 가격), 뒤 반등이 새 1파로 인정되면
            # = A 가 아니라 조정 전체(A·B·C) 끝 → 반등 = 새 1파(사용자 12/5 가온전선 11/9 저점, 같은 등급 조정이 짧아도 가격으로 충분하면 완성)
            gA = inter[-2]
            i1 = max((i for i, g in enumerate(inter[:-2]) if g['k'] == '1'), default=None)
            # 되돌림 = 일반 가격(피보나치 실무 기준): 몇 배 오른 큰 충격은 로그로 재면 −50% 조정도 23% 로 작아짐
            imp = abs(math.exp(inter[-3]['pb']) - math.exp(inter[i1]['pa'])) if i1 is not None else 0
            if imp and abs(math.exp(gA['pb']) - math.exp(gA['pa'])) >= TAIL_RETR[1] * imp:
                kuL = [dict(u, k='') for u in units if u['s'] >= gA['s']]
                # 상위로 올릴 하위 A·B·C = 그 등급 기간 하한(사용자 12/10: 3일 반등을 프라이머리 Ⓑ 로 세던 것 — 레인보우로보틱스 7/20~7/23)
                sp = _parse_tail(kuL, statistics.median(abs(x['pb'] - x['pa']) for x in kuL) * 1.5, si0=0, relax=True, tfloor=TAIL_INT_FLOOR[0]) if len(kuL) >= 5 else None
                # 등급 비례(12/6 재검증): 상위로 올라갈 하위 B = 하위 A 의 23.6%↑ 되돌림(얕은 B 를 (B) 로 올리지 않음)
                okB = sp and len(sp) >= 4 and abs(kuL[sp[1][1] - 1]['pb'] - kuL[sp[0][1] - 1]['pb']) >= TAIL_RETR[0] * abs(kuL[sp[0][1] - 1]['pb'] - kuL[sp[0][0]]['pa'])
                if okB and [x[2] for x in sp[:4]] == list('ABC1') and kuL[sp[2][1] - 1]['e'] == gA['e'] and (ck := _corr_kind(closes, kuL[sp[2][0]]['s'], kuL[sp[2][1] - 1]['e'])):
                    gs = []
                    for i2, j2, k2 in sp[:3]:
                        seg = [u for u in U if kuL[i2]['s'] <= u['s'] and u['e'] <= kuL[j2 - 1]['e']]
                        x = _merge(seg, [len(seg)])[0]
                        x.update(k=k2, live=False, disp=ck['ABC'.index(k2)])   # 콤보면 표기 W·X·Y
                        gs.append(x)
                    rest = [u for u in U if u['s'] >= gA['e']]
                    g1 = _merge(rest, [len(rest)])[0]
                    g1['k'] = '1'
                    inter = inter[:-2] + gs + [g1]
        flatA = set()

        def _mark_flat(seq):                                 # 플랫 A(뒤 B 가 A 를 90%↑ 되돌림, 일반 가격) = 안이 A·B·C(3파) 그대로
            for x, y in zip(seq, seq[1:]):
                if x['k'] == 'A' and y['k'] == 'B' and not x['live'] \
                        and abs(math.exp(y.get('px', y['pb'])) - math.exp(y['pa'])) >= FLAT_B * abs(math.exp(x['pb']) - math.exp(x['pa'])):
                    flatA.add((x['s'], x['e']))

        def _sub(g, mb, pdeg=None):                          # 파동 g 안을 같은 규칙으로 한 묶음(1~5 또는 A·B·C)만 다시 셈 — 못 나누면 같은 파동(dup)
            ku = [dict(u, k='') for u in units if u['s'] >= g['s'] and u['e'] <= g['e']]   # 뒤집힌 가격(하락장)으로 같은 규칙
            mot = g['k'] in '135' or (g['k'] in 'AC' and bear)
            if not mot and g['up'] != bear and g['live']:
                # 진행 중 반대 방향 조정(상승장 B 등): 문법(A = 하락)에 맞게 가격을 뒤집어 같은 규칙으로 셈(12/6 에이치브이엠 (B) 안 a·b·c)
                ku = [dict(u, up=not u['up'], pa=-u['pa'], pb=-u['pb'], ca=-u.get('ca', u['pa']), cb=-u.get('cb', u['pb']),
                           **({'now': -u['now']} if 'now' in u else {}), **({'px': -u['px']} if 'px' in u else {})) for u in ku]
            sp = None
            if (TAIL_C5 and g['k'] == 'C' or TAIL_A5 and g['k'] == 'A' and (g['s'], g['e']) not in flatA) and not bear and not g['live'] and not g['up'] and len(ku) >= 5:
                # 상승장 조정의 끝난 C(하락) = 원칙상 5파(지그재그 5-3-5·플랫 3-3-5): 가격을 뒤집어 하위 1~5 먼저, 안 되면 A·B·C(콤보 Y)
                # (사용자 12/7 레인보우로보틱스: C 안 반등이 a·b·c 'B' 로 나와 '상승이 분명한데 ABC 해석은 곤란')
                kf = [dict(u, up=not u['up'], pa=-u['pa'], pb=-u['pb'], ca=-u.get('ca', u['pa']), cb=-u.get('cb', u['pb']),
                           **({'px': -u['px']} if 'px' in u else {})) for u in ku]
                sp = _pt(kf, statistics.median(abs(x['pb'] - x['pa']) for x in kf) * 1.5, pdeg, g['s'], g['e'], si0=3, single=True,
                         tfloor=mb, live_t=max(mb, TAIL_LIVE_T)) if kf[0]['up'] else None
                if sp and ''.join(x[2] for x in sp) != '12345':
                    sp = None
                if sp:
                    # 등급 비례(사용자 12/7 레인보우로보틱스 7/20~7/23 반등 ≈ 4파): 1·3·5 안 하위 되돌림이 같은 등급 2·4파의 1.1배를 넘으면 1~5 아님
                    cr = min(abs(kf[j2 - 1]['pb'] - kf[i2]['pa']) for i2, j2, k2 in sp if k2 in '24')
                    if any(abs(u['pb'] - u['pa']) > 1.1 * cr for i2, j2, k2 in sp if k2 in '135' for u in kf[i2:j2] if not u['up']):
                        sp = None
            if not sp:
                sp = _pt(ku, statistics.median(abs(x['pb'] - x['pa']) for x in ku) * 1.5, pdeg, g['s'], g['e'], si0=3 if mot else 0, single=True,
                         tfloor=mb, live_t=max(mb, TAIL_LIVE_T)) if len(ku) >= 3 and ku[0]['up'] == ((g['up'] != bear) != (not mot and g['up'] != bear and g['live'])) else None
            Ug = [dict(u, k='') for u in U if u['s'] >= g['s'] and u['e'] <= g['e']]
            mustb = sorted(b for b, g_, k_ in pins if g_ == pdeg and k_ != '-' and g['s'] < b < g['e']) if pins and closes else []
            if mustb and sp and not set(mustb) <= {Ug[j2 - 1]['e'] for _, j2, _ in sp}:
                sp0, sp = sp, None                           # 사용자 고정점(마이너)이 거친 다리 경계가 아님 → 촘촘한 지그재그에 넣어 다시(12/8 레인보우로보틱스 마이너 4 끌기)
            else:
                sp0 = None
            if FINE_SUB and not sp and (mot or not g['up']) and not bear and not g['live'] and closes and pdeg in (('마이뉴트', '마이뉴트-') if DEG_SHIFT else ('마이너', '마이너-')):
                # 안 다리가 모자람(창 변동성이 커져 단위 다리 문턱이 커지면 작은 2·4파가 안 잡힘 — 사용자 12/7 '시계열로 계속 보정'):
                # 그 파동 구간만 더 촘촘한 종가 지그재그로 다시 나눠 1~5(하락 조정은 A·B·C)를 셈 — 마이너 = 1일~수일(사용자 12/7)
                fz = math.exp(abs(g['pb'] - g['pa'])) - 1
                for th_ in sorted({max(x, .01) for x in (fz * .1, fz * .07, fz * .05, .04, .03, .02, .015, .01)}, reverse=True):   # 지수처럼 되돌림이 얕은 추세(코스피 25/4~7 최대 2%)도 1% 까지
                    fu = _fine_units(closes, g['s'], g['e'], g['up'], th_, mustb)
                    if fu and (5 if mot else 3) <= len(fu) <= 15:
                        sp = _pt(fu, statistics.median(abs(x['pb'] - x['pa']) for x in fu) * 1.5, pdeg, g['s'], g['e'], si0=3 if mot else 0, single=True,
                                 tfloor=mb, live_t=max(mb, TAIL_LIVE_T))
                        if sp and ''.join(x[2] for x in sp) == ('12345' if mot else 'ABC'):
                            d_ = 1 if g['up'] else -1
                            if mot and mustb:                # 사용자 고정점: 등급 비례(권고)는 면제, 3대 규칙은 그대로(파서·_kids_valid)
                                okf = True
                            elif mot:                        # 등급 비례: 1·3·5 안 되돌림 ≤ 2·4파 1.1배
                                cr = min(abs(fu[j2 - 1]['pb'] - fu[i2]['pa']) for i2, j2, k2 in sp if k2 in '24')
                                okf = not any(abs(u['pb'] - u['pa']) > 1.1 * cr for i2, j2, k2 in sp if k2 in '135' for u in fu[i2:j2] if u['up'] != g['up'])
                            else:                            # C 끝 = 종가로 A 끝 넘음(절단 불인정)
                                okf = d_ * (fu[sp[2][1] - 1]['pb'] - fu[sp[0][1] - 1]['pb']) > 0
                            if okf and (not mustb or set(mustb) <= {fu[j2 - 1]['e'] for _, j2, _ in sp}):
                                Ug = [dict(u) for u in fu]
                                break
                        sp = None
            if not sp and sp0:
                sp = sp0                                     # 고정점을 못 지키면 거친 다리 해석 그대로(고정점 = 적용 못 함 표시)
            if sp:
                sub = []
                for i2, j2, k2 in sp:
                    x = _merge(Ug[i2:j2], [j2 - i2])[0]
                    x['k'] = k2
                    sub.append(x)
            else:
                sub = _label_kids(g, [dict(u) for u in U if u['s'] >= g['s'] and u['e'] <= g['e']], minbars=mb, prefer_abc=not bear)
            if SUB_VALID and len(sub) > 1 and not _kids_valid(sub, [u for u in (Ug if sp else U) if u['s'] >= g['s'] and u['e'] <= g['e']]):
                sub = [dict(g, dup=1)]                       # 3대 규칙·극점을 어긴 하위 라벨 → 틀린 글자 대신 위 등급과 같은 파동(사용자 12/7 전체 재검증)
            if any(c.get('hide') for c in sub) or (len(sub) == 1 and not g['live']):
                sub = [dict(g, dup=1)]
            for c in sub:
                c.pop('hide', None)
            return sub
        fin_ = [g for g in inter if not g['live']]
        if TAIL_PRIM_T and not DEG_SHIFT and fin_ and statistics.median(g['e'] - g['s'] for g in fin_) >= TAIL_PRIM_T:
            # 다시 센 파동이 수개월~1년(프라이머리 기간)이면 그 안 한 단계 아래를 인터미디에이트로(사용자 11/30: 한 달 넘는 파동 = 인터미디에이트 이상)
            ex = []
            for g in inter:
                sb = _sub(g, TAIL_INT_FLOOR[2], '인터미디에이트')
                if TAIL_CORR_END and len(sb) >= 2 and sb[-1]['live'] and not sb[-1].get('dup') and not sb[-2].get('dup') \
                        and sb[-1]['e'] - sb[-1]['s'] < TAIL_INT_FLOOR[0] and sb[-2]['e'] - sb[-2]['s'] < TAIL_INT_FLOOR[0] and sb[-1]['sz'] < TAIL_RETR[1] * sb[-2]['sz'] \
                        and not any(sb[-1]['s'] == b for b, g_, _ in pins if g_ == '인터미디에이트'):
                    # 막 시작한 짧은 인터미디에이트(3주 미만) 뒤 새 진행 파동도 3주 미만·38.2% 미만 되돌림 = 아직 앞 파동 안 마이너 되돌림 → 앞 파동이 진행 중(12/5)
                    a_, z_ = sb[-2], sb[-1]
                    sb = sb[:-2] + [dict(a_, e=z_['e'], pb=z_['pb'], cb=z_.get('cb', z_['pb']), sz=abs(z_['pb'] - a_['pa']), m=a_.get('m', 1) + z_.get('m', 1),
                                         live=True, px=(max if a_['up'] else min)(a_['pb'], z_.get('px', z_['pb'])))]
                # 안 나뉜 파동은 그 라벨 그대로 한 단계 아래로 — 단, 진행 중이면 그 파동의 첫 하위((1)·(A))로(사용자 12/7: 주봉 ① 안 첫 인터미디에이트가 (3) 으로 나오던 것)
                ex += [dict(c, dup=0, **({'k': '1' if c['k'] in '135' or (c['k'] in 'AC' and bear) else 'A'} if TAIL_LIVE_FIRST and c['live'] else {}))
                       if c.get('dup') else c for c in sb]
            inter = ex
        if C_EXT_LOW:
            inter = _c_ext_low(inter, U)
        _mark_flat(inter)
        for g in inter:
            minor += [dict(g, dup=1)] if g.get('dup') else _sub(g, TAIL_MID_FLOOR if DEG_SHIFT else TAIL_TFLOOR, '마이너')
        def _sig(c, sb, sib):                                # 긴 파동 안 하위 움직임이 같은 등급 파동만큼 큰가(깊은 되돌림 + 높은 상승)
            sz = [abs(x['pb'] - x['pa']) for x in sb]
            cnt = [i for i, x in enumerate(sb) if x['k'] in '24B']
            deep = any(i > 0 and sz[i] >= TAIL_RETR[1] * sz[i - 1] for i in cnt)
            mot = max([sz[i] for i, x in enumerate(sb) if x['k'] in '135AC'] + [0.0])
            return deep and (not sib or mot >= min(sib))

        def _ok5(w):                                         # 충격 5개 = 3대 규칙(로그 가격·방향 무관)
            d = 1 if w[0]['up'] else -1
            sz = [d * (x['pb'] - x['pa']) for x in w]
            if any(v <= 0 for v in (sz[0], sz[2], sz[4] if len(w) > 4 else 1)) or any(v >= 0 for v in (sz[1], sz[3] if len(w) > 3 else -1)):
                return False
            if d * (w[1]['pb'] - w[0]['pa']) <= 0 or (len(w) > 3 and d * (w[3]['pb'] - w[0]['pb']) <= 0):
                return False
            return len(w) < 5 or sz[2] >= min(sz[0], sz[4])

        def _ext_imp(G, xdeg):                               # 충격 묶음(1~5) 하나: 연장 자리 정하기
            mot = [c for c in G if c['k'] in '135']
            cand = []
            for c in mot:
                if c.get('dup') or c['e'] - c['s'] <= MINOR_MAX:
                    continue
                sb = _sub(c, TAIL_TFLOOR, xdeg + '-')
                if len(sb) != 5 or ''.join(x['k'] for x in sb) != '12345' or any(x.get('dup') for x in sb):
                    continue
                if _sig(c, sb, [abs(x['pb'] - x['pa']) for x in mot if x is not c]):
                    cand.append((c, sb))
            if not cand:
                return G                                     # 안 움직임이 작음 = 한 파동(부드러운 해석)
            longest = max(abs(x['pb'] - x['pa']) for x in mot)
            for c, sb in cand:                               # 지금 자리에서 연장 = 가장 긴 파동
                if abs(c['pb'] - c['pa']) >= longest - 1e-12:
                    return [dict(x, xg=c['k']) if x is c else x for x in G for x in ([x] if x is not c else [dict(y, xg=c['k']) for y in sb])]
            if len(G) == 5 and ''.join(x['k'] for x in G) == '12345' and len(cand) == 1:
                c, sb = cand[0]                              # 9마디로 펼쳐 1·3·5 연장 자리 다시 고르기
                L = [y for x in G for y in (sb if x is c else [x])]
                for e in (0, 2, 4):
                    parts = [[L[i]] for i in range(e)] + [L[e:e + 5]] + [[L[i]] for i in range(e + 5, 9)]
                    w = [dict(_merge(p, [len(p)])[0], k='12345'[t]) for t, p in enumerate(parts)]
                    xw = parts[e]
                    xs = [dict(_merge([y], [1])[0], k='12345'[t]) for t, y in enumerate(xw)]
                    if all(not y['live'] for y in L[:-1]) and _ok5(w) and _ok5(xs) \
                            and abs(w[e]['pb'] - w[e]['pa']) >= max(abs(w[t]['pb'] - w[t]['pa']) for t in (0, 2, 4)) - 1e-12 \
                            and all((max if w[t]['up'] else min)(y['pb'] for y in parts[t]) == w[t]['pb'] for t in range(5)):
                        out = []
                        for t, p in enumerate(parts):
                            if t == e:
                                out += [dict(y, k='12345'[u], xg='12345'[e], dup=0) for u, y in enumerate(p)]
                            else:
                                out.append(dict(w[t], dup=0))
                        return out
            return G                                         # 연장 자리가 안 맞음 = 한 파동(합침)

        def _ext(minor, xdeg):
            if EXT_SIG:
                mm, i = [], 0
                while i < len(minor):
                    c = minor[i]
                    if c['k'] == '1' and not c.get('dup'):
                        j = i + 1
                        while j < len(minor) and j - i < 5 and minor[j]['k'] == '12345'[j - i] and not minor[j].get('dup'):
                            j += 1
                        mm += _ext_imp(minor[i:j], xdeg)
                        i = j
                        continue
                    if not c.get('dup') and c['k'] not in '12345' and c['e'] - c['s'] > MINOR_MAX:
                        sb = _sub(c, TAIL_TFLOOR, xdeg + '-')   # 조정: 안 되돌림이 깊을 때만 나눠 표기(얕으면 한 파동)
                        banx = {b for b, g_, k_ in pins if k_ == '-' and g_ in (xdeg, xdeg + '-')}
                        if len(sb) > 1 and not any(x.get('dup') for x in sb) and not (banx and {x['e'] for x in sb[:-1]} & banx) and _sig(c, sb, None):
                            mm += [dict(x, xg=c['k']) for x in sb]
                            i += 1
                            continue
                    mm.append(c)
                    i += 1
                return mm
            mm = []
            for c in minor:
                if not c.get('dup') and c['e'] - c['s'] > MINOR_MAX:
                    sb = _sub(c, TAIL_TFLOOR, xdeg + '-')
                    banx = {b for b, g_, k_ in pins if k_ == '-' and g_ in (xdeg, xdeg + '-')}
                    if banx and {x['e'] for x in sb[:-1]} & banx:
                        sb = [c]
                    if len(sb) > 1 and not any(x.get('dup') for x in sb):
                        mm += [dict(x, xg=c['k']) for x in sb]
                        continue
                mm.append(c)
            return mm
        if MINOR_MAX and not DEG_SHIFT:                      # 마이너 = 1일~1주(사용자 11/30): 2주 넘는 마이너 파동은 그 안을 다시 나눠 연장 표기('C-1~4' 뒤 마지막 = 'C')
            mm = []
            for c in minor:
                if not c.get('dup') and c['e'] - c['s'] > MINOR_MAX:
                    sb = _sub(c, TAIL_TFLOOR, '마이너-')
                    banx = {b for b, g_, k_ in pins if k_ == '-' and g_ in ('마이너', '마이너-')}
                    if banx and {x['e'] for x in sb[:-1]} & banx:
                        sb = [c]                             # 사용자 제거점(12/6 LS ELECTRIC C-A·C-B): 연장 표기로 못 나누면 한 파동 그대로
                    if len(sb) > 1 and not any(x.get('dup') for x in sb):
                        mm += [dict(x, xg=c['k']) for x in sb]
                        continue
                mm.append(c)
            minor = mm
        def _wxy(minor, inter):
            # 3-3-3 조정 = 콤보 W·X·Y(사용자 12/5 원칙: 마지막 마디가 3파면 콤보) — 인터미디에이트 한 파동 안 마이너가 A·B·C 이고 A·C 가 둘 다 하위 a·b·c(연장 표기)면
            grp = []
            for i3, c in enumerate(minor):
                xg_ = c.get('xg')
                if xg_ and grp and grp[-1][0] == xg_ and minor[grp[-1][1][-1]].get('xg') == xg_ and minor[grp[-1][1][-1]]['k'] not in 'CE5':
                    grp[-1][1].append(i3)
                else:
                    grp.append((xg_ or c['k'], [i3]))
            for q in range(len(grp) - 2):
                (ka, ia), (kb, ib), (kc, ic) = grp[q:q + 3]
                if ka + kb + kc != 'ABC' or minor[ic[-1]]['live']:
                    continue
                s0, e0 = minor[ia[0]]['s'], minor[ic[-1]]['e']
                if not any(g['s'] == s0 and g['e'] == e0 for g in inter):
                    continue                                 # 인터미디에이트 한 파동 전체일 때만
                if ''.join(minor[x]['k'] for x in ia) == 'ABC' and ''.join(minor[x]['k'] for x in ic) == 'ABC':
                    for (k0, ix), nk in zip(grp[q:q + 3], 'WXY'):
                        for x in ix:
                            if minor[x].get('xg'):
                                minor[x] = dict(minor[x], xg=nk)
                            else:
                                minor[x] = dict(minor[x], k=nk)
            return minor
        if TAIL_WXY and not DEG_SHIFT:
            minor = _wxy(minor, inter)
        new = minor
        if DEG_SHIFT:                                        # 인터미디에이트(계산 안 마이너) 안을 한 묶음 더 = 마이너(계산 안 마이뉴트)
            tiny = []
            _mark_flat(minor)
            for g in minor:
                if g.get('dup'):                             # 인터미디에이트로 못 나눈 프라이머리 = 그 안을 바로 마이너로(인터미디에이트 = 프라이머리와 같은 파동)
                    sb = _sub(dict(g, dup=0), TAIL_TFLOOR, '마이뉴트') if not g['live'] or g['e'] - g['s'] >= TAIL_LIVE_T else [dict(g, dup=1)]
                    if len(sb) > 1 and ''.join(x['k'] for x in sb) == '12345' and not any(g['s'] < b_ < g['e'] for b_, g_, _ in pins if g_ == '마이뉴트'):
                        cr_ = min(abs(x['pb'] - x['pa']) for x in sb if x['k'] in '24')   # 등급 비례: 1·3·5 안 되돌림 ≤ 2·4파 1.1배(아니면 안 나눔)
                        if any(abs(u['pb'] - u['pa']) > 1.1 * cr_ for x in sb if x['k'] in '135' for u in units if x['s'] <= u['s'] and u['e'] <= x['e'] and u['up'] != x['up']):
                            sb = []
                    tiny += [dict(g, dup=1, xg=None)] if len(sb) <= 1 or any(x.get('dup') for x in sb) else sb
                else:
                    tiny += _sub(g, TAIL_TFLOOR, '마이뉴트')
            if MINOR_MAX:
                tiny = _ext(tiny, '마이뉴트')
            if TAIL_WXY:
                tiny = _wxy(tiny, minor)
    i0 = next((i for i, c in enumerate(mid) if c['e'] > L0), len(mid))
    if i0 < len(mid) and mid[i0]['s'] < L0:                  # 기준점을 가로지르는 앞 다리는 기준점에서 자름
        mid[i0] = dict(mid[i0], e=L0, pb=U[0]['pa'], live=False)
        i0 += 1
    mid[i0:] = new
    if low is not None:
        j0 = next((i for i, c in enumerate(low) if c['e'] > L0), len(low))
        if j0 < len(low) and low[j0]['s'] < L0:
            low[j0] = dict(low[j0], e=L0, pb=U[0]['pa'], live=False)
            j0 += 1
        sub = []
        if DEG_SHIFT and inter:
            sub = tiny
            low[:] = [dict(c, dup=1, xg=None) for c in mid[:i0]]   # 기준점 앞 = 위 등급(계산 안 마이너)과 같은 파동(안 나눔)
            j0 = len(low)
        else:
            for g in new:
                sub += _label_kids(dict(g, k=g['k']), [dict(u) for u in U if u['s'] >= g['s'] and u['e'] <= g['e']])
        low[j0:] = sub
    if inter:
        blocks = [([g], 'lab' + g.get('disp', g['k'])) for g in inter]      # 인터미디에이트 행 = 다시 센 파동 그대로
    else:
        blocks, run = [], []
        for g in new:
            if run and g['k'] in 'A1':
                blocks.append((run, 'cor' if run[0]['k'] == 'A' else 'imp'))
                run = []
            run.append(g)
        blocks.append((run, 'cor' if run[0]['k'] == 'A' else 'imp'))
    jx = max([j for j, P in enumerate(par) if P['e'] <= L0] or [-1])
    return jx, blocks, dict(par[jx], anchor='full', e=L0) if jx >= 0 else None


def tail_abc(par, mid, low, units):
    """마지막으로 끝난 상승 충격 X(마이너 5파로 끝남) 뒤 끝 구간을 _parse_tail 로 다시 셈 — 마이너 = 묶은 파동, 마이뉴트 = 단위 다리.
    반환: (X 위치, 묶음 목록[(파동들, 'cor'|'imp')]) 또는 None"""
    kids = lambda P: [c for c in mid if c['s'] >= P['s'] and c['e'] <= P['e']]
    cands = list(range(len(par) - 2, -1, -1))
    cut = _cut_top(par, low, units) if low else None
    if cut:
        cands = [len(par) - 1]
    else:
        r = _tail_up(par, mid, low, units, kids)
        if r is not None:
            return r or None
    for jx in cands:
        X = par[jx]
        if cut:
            X, kx = cut
            i0 = next(i for i, c in enumerate(mid) if c['e'] > X['s'])
            mid[i0:] = kx                                    # 진행 중 상위 파동의 고점 앞 = 1~5
        else:
            kx = kids(X)
        if X['live'] or not X['up'] or not kx or kx[-1]['e'] != X['e'] or kx[-1]['k'] != '5' or kx[-1].get('hide') or not kx[-1]['up']:
            continue
        T = X['e']
        if len(kx) >= 2:                                     # 5파 연장: 4파 끝 아래로 내려가기 전에 더 높은 고점이 나오면 5파가 거기까지 이어짐
            fl, top = kx[-2]['pb'], kx[-1]['pb']
            for u in units:
                if u['s'] < T:
                    continue
                if not u['up'] and u['pb'] <= fl:
                    break
                if u['up'] and u['pb'] > top:
                    T, top = u['e'], u['pb']
            if T != X['e']:
                g5 = dict(kx[-1], e=T, pb=top, cb=next(u['cb'] for u in units if u['e'] == T))
                sub5 = _label_kids(g5, [dict(u, k='') for u in units if u['s'] >= kx[-1]['s'] and u['e'] <= T])
                if any(c.get('hide') for c in sub5):
                    T = X['e']                               # 연장된 5파 안을 원칙대로 못 나누면 연장 아님
                else:
                    kx[-1].update(e=T, pb=g5['pb'], cb=g5['cb'], m=len(sub5))
                    X['ext'], X['sub5'] = T, sub5
        U = [dict(u, k='') for u in units if u['s'] >= T]
        if not U or U[0]['s'] != T or U[0]['up']:
            return None
        ref = statistics.median(abs(c['pb'] - c['pa']) for c in kx)
        path = _parse_tail(U, ref)
        if not path:
            return None
        new = []
        for i, j, k in path:
            g = _merge(U[i:j], [j - i])[0]
            g['k'] = k
            new.append(g)
        i0 = next(i for i, c in enumerate(mid) if c['e'] > kx[-1]['s'])
        mid[i0:] = [kx[-1]] + new                            # 5파(연장됐으면 그 끝까지) 뒤는 다시 센 파동으로
        if low is not None:
            j0 = next((i for i, c in enumerate(low) if c['s'] >= T), len(low))
            sub = []
            for g in new:
                sub += _label_kids(g, [dict(u) for u in U if u['s'] >= g['s'] and u['e'] <= g['e']])
            low[j0:] = sub
            if X.get('cut'):                                 # 고점 앞 1~5 안 하위 다시 붙임
                a0 = next((i for i, c in enumerate(low) if c['s'] >= X['s']), j0)
                src = [u for u in units if u['s'] >= X['s'] and u['e'] <= T]
                low[a0:j0] = [c for g in kx for c in _label_kids(g, [dict(u, k='') for u in src if u['s'] >= g['s'] and u['e'] <= g['e']])]
                j0 = next((i for i, c in enumerate(low) if c['s'] >= T), len(low))
            if X.get('ext'):                                 # 연장된 5파 안 하위 다시 붙임
                a0 = next((i for i, c in enumerate(low) if c['s'] >= kx[-1]['s']), j0)
                low[a0:j0] = X['sub5']
        blocks, run = [], []
        for g in new:
            if run and (g['k'] in 'A1'):
                blocks.append((run, 'cor' if run[0]['k'] == 'A' else 'imp'))
                run = []
            run.append(g)
        blocks.append((run, 'cor' if run[0]['k'] == 'A' else 'imp'))
        return jx, blocks, X
    return None


def _sig_split(units, motive, pk, minbars=0):
    """units 를 5개(충격, 3대 규칙)·3개(조정, B ≤ A 161.8%) 묶음으로 — 규칙을 지키는 묶음 중 파동 크기 합이 가장 큰 것(가장 큰 꺾임을 경계로)"""
    t = 5 if motive else 3
    n = len(units)
    if n < t or (n - t) % 2 or n > 61:
        return None
    best, bs = None, None
    for sizes in _odd_parts(n, t):
        if not _span_ok(units, sizes, '12345' if motive else 'ABC'):
            continue
        g = _merge(units, sizes)
        if minbars and any(x['e'] - x['s'] < minbars for x in g):
            continue                                         # 등급 기간 하한(마이너 = 수주)
        if motive and not imp_ok(g) and not (pk in '15AC' and DIAG_PEN is not None and diag_ok(g)):
            continue                                         # 1·5·A·C 자리는 대각 삼각형(4파 겹침) 허용
        if not motive and abs(g[1]['pb'] - g[1]['pa']) > B_HARD * abs(g[0]['pb'] - g[0]['pa']):
            continue
        sc = sum(abs(x['pb'] - x['pa']) for x in g)
        if bs is None or sc > bs:
            best, bs = g, sc
    if best:
        for x, k in zip(best, '12345' if motive else 'ABC'):
            x['k'] = k
    return best


def _kids_valid(sub, units):
    """하위 라벨 검사(사용자 12/7 전체 재검증): 1~5 = 2파 > 1파 시작·3파 > 1파 끝·4파 > 1파 끝(영역 침범 불가)·5파 > 3파 끝·3파 최단 아님,
    A·B·C = C > A 끝·B ≤ A 의 161.8%, 끝난 하위 파동 끝 = 그 구간 극점(일 종가). 진행 중 마지막 파동 끝은 검사 안 함."""
    labs = ''.join(x['k'] for x in sub)
    if not sub[0].get('k'):
        return True
    d = 1 if sub[0]['up'] else -1
    v = [d * sub[0]['pa']] + [d * x['pb'] for x in sub]
    done = [not x['live'] for x in sub]
    if labs[:1] == '1':
        if labs != '12345'[:len(labs)]:
            return False
        if len(v) > 2 and done[1] and v[2] <= v[0]:
            return False
        if len(v) > 3 and done[2] and v[3] <= v[1]:
            return False
        if len(v) > 4 and done[3] and v[4] <= v[1]:
            return False
        if len(v) > 5 and done[4]:
            if not _beyond(sub[4]['pb'], sub[2]['pb'], sub[4].get('hx'), sub[2].get('hx'), d):   # 5파 > 3파 끝(종가 1% 이내 = 장중 극점, TIE_X)
                return False
            l1, l3, l5 = v[1] - v[0], v[3] - v[2], v[5] - v[4]
            if l3 < l1 and l3 < l5:
                return False
    elif labs[:1] == 'A' and labs in ('AB', 'ABC'):
        if len(v) > 2 and done[1] and abs(v[2] - v[1]) > 1.618 * abs(v[1] - v[0]):
            return False
        if len(v) > 3 and done[2] and not _beyond(sub[2]['pb'], sub[0]['pb'], sub[2].get('hx'), sub[0].get('hx'), d):   # C > A 끝(TIE_X)
            return False
    for x in sub:
        if x['live']:
            continue
        dx = 1 if x['up'] else -1
        if any(_beyond(u['pb'], x['pb'], u.get('hx'), x.get('hx'), dx) for u in units if x['s'] <= u['s'] and u['e'] <= x['e'] and u['up'] == x['up']):   # 종가 1% 이내 = 장중 극점으로 가림(TIE_X, 다시 세기와 같은 기준)
            return False
    return True


def _label_kids(g, kids, minbars=0, prefer_abc=False):
    """끝 구간 마이너 파동 g 안 단위 다리에 마이뉴트 라벨: 충격(1·3·5) = 1~5(넘치면 5묶음), 조정(B·2·4) = A·B·C(삼각형·복합 포함),
    A·C = 5개 충격 먼저, 안 되면 3개 조정(플랫 A·지그재그 변형). 진행 중이면 앞부분 묶음. 못 붙이면 숨김, 1개면 같은 파동(dup)."""
    k, n = g['k'], len(kids)
    if n == 1:
        kids[0]['k'], kids[0]['dup'] = k, 1
        return kids
    tries = [True, False] if k in 'AC' else [True] if k in '135' else [False]
    if n > 41:
        kids = _coarsen(kids, 41)                            # 너무 잘면 큰 꺾임만(계산 한도)
        n = len(kids)
    if not g['live'] and k in 'AC' and n > 5:
        a, b = _sig_split([dict(c, k='') for c in kids], True, k, minbars), _sig_split([dict(c, k='') for c in kids], False, k, minbars)
        sig = lambda r: sum(abs(x['pb'] - x['pa']) for x in r) if r else -1
        if prefer_abc and k == 'A' and b:
            return b                                         # 상승장 조정의 A = 하위 A·B·C 우선(사용자: 하락 1~5 대신 A·B·C)
        if a or b:
            return a if sig(a) >= sig(b) else b              # A·C: 하위 5개·3개 중 더 큰 꺾임을 경계로 쓰는 쪽
    for mot in tries:
        cp = [dict(c, k='') for c in kids]
        if g['live']:
            res = _best_partial(cp, mot, k, minbars)
            if res is not None and res[-1]['e'] != kids[-1]['e']:
                res[-1]['e'] = kids[-1]['e']
        elif minbars and n <= 5 and any(c['e'] - c['s'] < minbars for c in cp):
            res = _sig_split(_coarsen(cp, 3), mot, k, minbars) if n > 3 and not mot else None
        elif mot and n == 5 and imp_ok(cp):
            res = cp
            for c, kk in zip(res, '12345'):
                c['k'] = kk
        elif not mot and n == 3:
            res = cp
            for c, kk in zip(res, 'ABC'):
                c['k'] = kk
        elif not mot and n == 5 and tri(cp):
            res = cp
            for c, kk in zip(res, 'ABCDE'):
                c['k'] = kk
        else:
            res = _sig_split(cp, mot, k, minbars)
        if res:
            return res
    if not g['live'] and n > 5:                              # 잔 꺾임 때문에 안 나뉘면 작은 꺾임을 합쳐 가며 다시(하위 = 더 큰 꺾임만)
        for mot in tries:
            for mx in (15, 11, 9, 7, 5):
                us = _coarsen([dict(c, k='') for c in kids], mx)
                if len(us) < n and len(us) % 2 and len(us) >= (5 if mot else 3):
                    res = _sig_split(us, mot, k, minbars)
                    if res:
                        return res
    for c in kids:
        c['hide'] = 1
    return kids


def _block_keys(X, blocks, prev, prim):
    """끝 구간 묶음(조정·충격)의 인터미디에이트 라벨: 첫 조정 = 앞 충격 다음 순서(프라이머리 첫 마디면 조정일 때만 A), 이후 차례로. 못 정하면 None(숨김)"""
    if blocks and blocks[0][1].startswith('lab'):
        return [b[1][3:] for b in blocks]
    P1 = next((p for p in prim if p['s'] == X.get('we', X['e'])), None) if prim else None
    dn = [g for g in blocks[0][0] if not g['up']]
    mot1 = P1 is not None and (P1['k'] in '135C' or (P1['k'] == 'A' and P1['m'] == 5))
    if blocks[0][1] == 'imp':                                # 조정 D 뒤 새 충격
        k = '1' if mot1 else ({'2': '3', '4': '5'}.get(X['k']) if P1 is None else None)
    elif P1 is not None:
        k = None if mot1 else 'A'
    else:
        k = _cor_key(X, dn, prev)
    out = [k]
    for _, kind in blocks[1:]:
        k = ({'2': '3', '4': '5'}.get(k) if kind == 'imp' else _NEXT.get(k)) if k else None
        out.append(k)
    return out


def tail(P, kids):
    """시작이 자료 창 앞에서 잘린 완료 상위 파동: 보이는 하위 다리를 끝에 맞춰 라벨(충격 = …3·4·5, 조정 = …B·C).
    하위가 원칙 수보다 많으면 끝 다리들을 원칙 수로 묶은 것처럼 볼 수 없으므로 라벨 숨김."""
    motive = P['k'] in '135C' or (P['k'] == 'A' and P['m'] == 5)
    keys = '12345' if motive else 'ABC'
    n = len(kids)
    for c in kids:
        c.pop('xg', None)
    if n > len(keys) or kids[-1]['up'] != P['up']:
        for c in kids:
            c['hide'] = 1
        return
    for c, k in zip(kids, keys[-n:]):
        c['k'] = k
    if n == 1:
        kids[0]['dup'] = 1


def enforce(parent, mid, merge=True):
    """불변 원칙 강제(마지막 단계): 상위 파동 안 하위 라벨이 원칙에 어긋나면(예: 새 하락 ① 안에 앞 상승의 (4)·(5)가 이어짐,
    4파가 1파 영역 침범) 하위 다리를 원칙을 지키는 묶음으로 합침(그 상위 파동 안에서만 — 전환점 손실 최소).
    못 고친 상위 파동 수를 돌려줌."""
    bad = 0
    for P in parent:
        kids = [c for c in mid if c['s'] >= P['s'] and c['e'] <= P['e']]
        for c in kids:
            c.pop('hide', None)                              # 앞 단계(라벨이 바뀌기 전) 판단은 버리고 지금 라벨로 다시 판단
        if kids and P['s'] < 0 and not P['live'] and kids[-1]['e'] == P['e']:
            tail(P, kids)                                    # 시작이 일봉 창 앞에서 잘린 상위 파동 = 보이는 하위는 끝부분(…4·5, …B·C)
            continue
        if not kids or kids[0]['s'] != P['s'] or (kids[-1]['e'] != P['e'] and not P['live']):
            continue
        if valid(P, kids):
            continue
        motive = P['k'] in '135C' or (P['k'] == 'A' and P['m'] == 5)
        for c in kids:
            c.pop('xg', None)
        new = _best_partial(kids, motive, P['k']) if P['live'] else (_best_split(kids, motive, P['k']) if merge else None)
        if new is None or not valid(P, new):
            bad += 1                                         # 원칙대로 붙일 수 없음(예: 충격인데 하위 3개) → 틀린 라벨은 표시 안 함
            for c in kids:
                c['hide'] = 1
            continue
        i = mid.index(kids[0])
        mid[i:i + len(kids)] = new
    return bad


def range_ext(H, L):
    """봉 구간 [a, b] 최고 고가(sg=+1)·최저 저가(sg=-1)를 O(1)로 답하는 표(희소 표)."""
    tabs = {1: [list(H)], -1: [list(L)]}
    for sg, f in ((1, max), (-1, min)):
        t = tabs[sg]
        w = 1
        while 2 * w <= len(H):
            p = t[-1]
            t.append([f(p[i], p[i + w]) for i in range(len(p) - w)])
            w *= 2

    def q(a, b, sg):
        if a > b:
            a, b = b, a
        t = tabs[sg]
        r = (b - a + 1).bit_length() - 1
        f = max if sg > 0 else min
        return f(t[r][a], t[r][b - (1 << r) + 1])
    return q


def count_all(H, L, C, th, degs, must=(), bar=False, V=None, rg=True, CH=None, CL=None, ext=False, enf=True):
    """여러 등급을 아래에서 위로 세고(꺾임 묶기), 라벨은 위에서 아래로 다시 붙임.
    반환: {등급: [{'s','e' 봉 번호, 'k' 라벨키, 'up' 상승 다리, 'm' 하위 수, 'live' 진행 중}]}"""
    P = zigzag(H, L, th)
    rmq = range_ext(H, L)
    CH, CL = CH or C, CL or C                                # 고점·저점 날의 일 종가(주봉 = 고가일·저가일 종가)
    pc = lambda p: (CH if p[1] == 'H' else CL)[p[0]]
    vol = None
    if V and any(V):
        cs = [0.0]
        for x in V:
            cs.append(cs[-1] + (x or 0))
        vol = lambda a, b: (cs[b + 1] - cs[a]) / (b - a + 1) if b >= a else None   # 봉 a~b 평균 거래량
    cutb = set()                                             # 상위(주봉) 경계 봉 → 가장 가까운 지그재그 피벗(3봉 이내)
    for b in must:
        near = min(P, key=lambda p: abs(p[0] - b), default=None)
        if near and abs(near[0] - b) <= 3:
            cutb.add(near[0])
    out = {}
    for deg in degs:
        cut = [i for i, p in enumerate(P) if p[0] in cutb]
        legs = count_level(P, rmq, cut=cut, bar=bar, vol=vol, sh=rg, pc=pc) or count_level(P, rmq, True, cut, bar, vol, sh=rg, pc=pc)
        if len(legs) < 2:
            break
        out[deg] = [{'s': P[a][0], 'e': P[k][0], 'k': POS[pos], 'up': P[a][1] == 'L', 'sz': abs(math.log(P[k][2] / P[a][2])), 'pa': math.log(P[a][2]), 'pb': math.log(P[k][2]), 'ca': math.log(pc(P[a])), 'cb': math.log(pc(P[k])),
                     'm': k - a, 'live': k == len(P) - 1, 'px': math.log((max if P[a][1] == 'L' else min)(q[2] for q in P[a + 1:k + 1]))} for a, k, pos, d in legs]
        P = [P[legs[0][0]]] + [P[k] for _, k, _, _ in legs]   # 상위 등급 후보 피벗 = 이번 등급 경계
    names = list(out)
    for j, (hi, lo) in enumerate(zip(names[::-1], names[::-1][1:])):
        if REGROUP and (rg is True or (rg and hi in rg)):
            regroup(out[hi], out[lo], out.get(names[::-1][j + 2]) if j + 2 < len(names) else None)
        relabel(out[hi], out[lo])
        if ext:
            extlabel(out[hi], out[lo])                       # 원칙보다 하위가 많은 상위 파동 = 연장 표기(relabel이 건너뛴 것)
        if ENFORCE and enf:
            enforce(out[hi], out[lo], ENF_MERGE if rg is not True else True)   # 그래도 원칙 위반이면 그 안에서만 묶어 고침(주봉 완료 파동은 숨김)
    return out


def weekly(bars):
    """일봉 → 주봉(고가·저가 날짜 보존)."""
    import datetime as dt
    W = []
    for b in bars:
        y, w, _ = dt.date.fromisoformat(b['time']).isocalendar()
        if not W or W[-1]['k'] != (y, w):
            W.append({'k': (y, w), 'high': b['high'], 'low': b['low'], 'close': b['close'], 'hd': b['time'], 'ld': b['time'],
                      'hc': b['close'], 'lc': b['close'], 'volume': b.get('volume') or 0, 'hcd': b['time'], 'lcd': b['time'], 'mxc': b['close'], 'mnc': b['close']})
        else:
            x = W[-1]
            if b['high'] >= x['high']:
                x['high'], x['hd'], x['hc'] = b['high'], b['time'], b['close']
            if b['low'] <= x['low']:
                x['low'], x['ld'], x['lc'] = b['low'], b['time'], b['close']
            if b['close'] >= x['mxc']:
                x['mxc'], x['hcd'] = b['close'], b['time']   # 주중 최고·최저 종가 날(일봉 뼈대 = 종가일 때 경계 날짜)
            if b['close'] <= x['mnc']:
                x['mnc'], x['lcd'] = b['close'], b['time']
            x['close'] = b['close']
            x['volume'] += b.get('volume') or 0
    return W


def weekly_count(H, L, C, V=None, CH=None, CL=None):
    """주봉 등급을 여러 지그재그 문턱(WK_KS)으로 세고, 큰 등급(프라이머리·사이클) 경계가 다른 문턱 결과와
    가장 많이 겹치는 것(합의안)을 고름 — 문턱 하나에 따라 구조가 흔들리지 않게."""
    _, lo, hi = WK_TH
    outs = [count_all(H, L, C, auto_th(H, L, C, k, lo, hi), [WEEK_DEG0] + WEEKLY_DEG, bar=WK_BAR, V=V, rg=WK_RG, CH=CH, CL=CL, ext=WK_EXT) for k in WK_KS]
    if len(outs) == 1:
        return outs[0]
    bset = [{x['e'] for deg in WEEKLY_DEG for x in o.get(deg, []) if not x['live']} for o in outs]
    def agree(a, b):
        return sum(any(abs(x - y) <= 2 for y in b) for x in a) / (len(a) or 1)
    sc = [sum(agree(bset[i], bset[j]) for j in range(len(outs)) if j != i) for i in range(len(outs))]
    return outs[max(range(len(outs)), key=lambda i: (sc[i], -abs(i - len(outs) // 2)))]


def _extra(deg, x):
    """lv 행 뒤 값: 6번째 = 1 상위와 같은 파동(위 등급 켜지면 글자 생략)·2 원칙대로 못 붙인 하위(글자 항상 생략), 7번째 = 속한 연장 파동 표기"""
    d = 2 if x.get('hide') else (1 if x.get('dup') else 0)
    if x.get('xg'):
        return (d, sym(deg, x['xg']))
    return (d,) if d else ()


_NEXT = {'1': '2', '3': '4', '5': 'A', 'A': 'B'}


def _cor_key(X, R, prev):
    """vis_abc 로 하나로 묶인 상위 조정의 라벨: 앞 충격 X 다음 순서(1→2, 3→4, 5→A, A→B), 규칙 위반이면 None(라벨 숨김).
    prev: X 앞 같은 등급 파동들(4파 겹침 검사용)."""
    k = _NEXT.get(X['k'])
    d = 1 if X['up'] else -1
    ext = min(d * P['pb'] for P in R if P['up'] != X['up']) if any(P['up'] != X['up'] for P in R) else None
    if k is None or ext is None:
        return k
    if k == '2' and ext <= d * X['pa']:
        return None                                          # 2파가 1파 시작을 넘음
    if k == '4' and len(prev) >= 2 and ext <= d * prev[-2]['pb']:
        return None                                          # 4파가 1파 영역 침범
    return k


def _merge_par(par, jx, nr):
    """일봉 3등급: 상위(인터미디에이트) R 을 하나의 조정으로 합침"""
    X, R = par[jx], par[jx + 1:jx + 1 + nr]
    k = _cor_key(X, R, par[:jx])
    m = dict(R[0], e=R[-1]['e'], pb=R[-1]['pb'], live=R[-1]['live'], m=nr, k=k or 'A')
    if k is None:
        m['hide'] = 1
    par[jx + 1:jx + 1 + nr] = [m]


def _cut_L0(rows, L0, l0low, px=None):
    """L0 뒤 행을 뺌. L0 를 가로지르는 행: 그 행 방향과 L0(저점/고점)가 맞으면 L0 에서 끝,
    어긋나면 앞 행 끝에서 L0 까지 같은 방향으로 더 갔을 때만(일 종가) 앞 행을 L0 까지 늘림. 그것도 아니면 None(px 없으면 L0 에서 자름)"""
    keep = []
    for r in rows:
        if r[0] <= L0 and not r[2]:
            keep.append(r)
        elif r[3] < L0:
            if bool(r[4]) != l0low or (not keep and px is None):
                keep.append((L0, r[1], 0) + tuple(r[3:]))
            elif px is None:
                keep[-1] = (L0,) + tuple(keep[-1][1:])
            else:
                a_, b_ = (px(keep[-1][0]) if keep else None), px(L0)
                if a_ is None or b_ is None or (b_ > a_ if l0low else b_ < a_):
                    return None
                keep[-1] = (L0,) + tuple(keep[-1][1:])
    return keep


def _up_cycle(res, daily, L0):
    """DEG_SHIFT 아래에서 위로(사용자 12/6·12/8): 기준점 L0 뒤 사이클(계산 안 프라이머리) 행 = 일봉 다시 센 프라이머리(계산 안 인터미디에이트)를
    충격(1~5)·조정(A·B·C) 묶음으로 묶은 것, 라벨 = 앞 사이클 다음 순서. L0 를 가로지르는 주봉 행은 L0 에서 끝(방향이 어긋나면 앞 행을 L0 까지)"""
    R = dict(res)
    P, I = R.get(WEEKLY_DEG[0]), R.get(WEEK_DEG0)
    if P is None or not I:
        return
    post = [r for r in I if r[3] >= L0]
    if not post:
        return
    l0low = bool(post[0][4])
    keep = _cut_L0(P, L0, l0low, {b['time']: b['close'] for b in daily}.get)
    if keep is None:
        keep = _cut_L0(P, L0, l0low)
    runs = []
    for r in post:
        k = _unsym(WEEK_DEG0, r[1]) or '?'
        if not runs or (k in ('1', 'A', 'W') and _unsym(WEEK_DEG0, runs[-1][-1][1]) in ('5', 'C', 'E', 'Y', 'Z')):
            runs.append([r])
        else:
            runs[-1].append(r)
    pk = _unsym(WEEKLY_DEG[0], keep[-1][1]) if keep and keep[-1][0] == L0 else None
    new = []
    rel = {}
    for run in runs:
        imp = (_unsym(WEEK_DEG0, run[0][1]) or '') in '12345'
        if imp:
            k = {'2': '3', '4': '5', 'B': 'C', 'X': 'Y'}.get(pk, '1')
            if pk in ('A', 'W') and len(run) <= 3 and ''.join(_unsym(WEEK_DEG0, r[1]) or '' for r in run) == '123'[:len(run)]:
                k = {'A': 'B', 'W': 'X'}[pk]                # 앞 사이클 A 뒤 = B(조정): 그 안 프라이머리 1·2·3 → Ⓐ·Ⓑ·Ⓒ(지그재그, 첫 마디 = 충격)
                for r in run:
                    rel[r[0]] = sym(WEEK_DEG0, 'ABC'[int(_unsym(WEEK_DEG0, r[1])) - 1])
        else:
            k = {'1': '2', '3': '4', '5': 'A', 'A': 'B', 'B': 'C', 'W': 'X', 'X': 'Y'}.get(pk, 'A')
        new.append((run[-1][0], sym(WEEKLY_DEG[0], k), run[-1][2], run[0][3], run[0][4]))
        pk = k
    if rel:
        I[:] = [(r[0], rel[r[0]]) + tuple(r[2:]) if r[3] >= L0 and r[0] in rel else r for r in I]
    P[:] = keep + new


def _tail_rows(res, par, daily, jx, blocks, X, prim=(), wint=None):
    """주봉 인터미디에이트 행: 다시 센 구간 시작(L0) 뒤 행들을 묶음(조정·충격)별 한 행씩으로 바꿈 — L0 를 가로지르는 행은 L0 에서 자름"""
    L0 = daily[blocks[0][0][0]['s']]['time']
    if X is None:
        X = {'k': '', 'up': False, 'pa': 0.0, 'e': blocks[0][0][0]['s']}
        ks = _block_keys(X, blocks, [], ())
    else:
        xw = wint[X['wi']][0]
        ks = _block_keys(dict(X, we=xw['e']), blocks, [x for x, _ in wint[:X['wi']]], prim)
    for deg, rows in res:
        if deg != WEEK_DEG0:
            continue
        new = [(daily[b[-1]['e']]['time'], sym(deg, k or 'A'), int(b[-1]['live']), daily[b[0]['s']]['time'], int(b[0]['up'])) + ((2,) if k is None else ())
               for (b, _), k in zip(blocks, ks)]
        if DEG_SHIFT:                                        # 기준점을 가로지르는 행: 방향이 맞으면 기준점에서 끝, 어긋나면 앞 행을 기준점까지(일 종가 확인)
            l0low = bool(blocks[0][0][0]['up'])
            keep = _cut_L0(rows, L0, l0low, {b['time']: b['close'] for b in daily}.get)
            rows[:] = (keep if keep is not None else _cut_L0(rows, L0, l0low)) + new
            continue
        keep = []
        for r in rows:
            if r[0] <= L0 and not r[2]:
                keep.append(r)
            elif r[3] < L0:
                keep.append((L0, r[1], 0) + tuple(r[3:]))      # 기준점을 가로지르는 행 = 기준점에서 끝남
        rows[:] = keep + new

def _merge_rows(res, wint, par, jx, nr, prim=()):
    """주봉 인터미디에이트 행에서 R 을 하나의 조정 행으로 합침(라벨 = 앞 충격 다음 순서, 규칙 위반이면 숨김).
    R 이 새 프라이머리 파동의 첫 마디면 그 프라이머리가 조정일 때만 (A), 충격이면 숨김(상위와 어긋나는 라벨을 그리지 않음)."""
    X, R = par[jx], par[jx + 1:jx + 1 + nr]
    xe = wint[X['wi']][0]['e']
    P1 = next((p for p in prim if p['s'] == xe), None)
    if P1 is not None:
        k = None if (P1['k'] in '135C' or (P1['k'] == 'A' and P1['m'] == 5)) else 'A'
    else:
        k = _cor_key(X, R, [x for x, _ in wint[:X['wi']]])
    for deg, rows in res:
        if deg != WEEK_DEG0:
            continue
        a, b = R[0]['wi'], R[-1]['wi']
        r0, r1 = rows[a], rows[b]
        row = (r1[0], sym(deg, k or 'A'), r1[2], r0[3], r0[4]) + ((2,) if k is None else ())
        rows[a:b + 1] = [row]
        wint[a:b + 1] = [(dict(wint[a][0], k=k or 'A', live=R[-1]['live']), row)]


def _pin_zz(zz, pz, H=None, L=None, ins=False):
    """사용자 고정점(봉 번호, 고점 여부)을 지그재그 피벗에 넣음 — 고정점 옆에 같은 종류가 오면 고정점이 아닌 쪽을 빼고(ins=False,
    단 마지막 진행 중 극점은 안 뺌), ins=True 거나 마지막이면 그 사이 반대 극점을 넣음(뒤 추세 보존). 고정점이 아닌 둘은 덜 극단인 쪽을 뺌"""
    P = [x for x in zz if x[0] not in {b for b, *_ in pz}] + [(b, 'H' if up else 'L', v, x_[0] if x_ else 1) for b, up, v, *x_ in pz]   # 4번째 2 = 추가점(사이 극점 넣기 우선)
    P.sort(key=lambda x: x[0])
    q = 0
    while q < len(P) - 1:
        a, c = P[q], P[q + 1]
        if a[1] != c[1]:
            q += 1
            continue
        if len(a) > 3 and len(c) > 3:
            return zz                                        # 고점 둘(저점 둘)을 연달아 고정 = 불가 → 고정점 무시
        if (len(a) > 3 or len(c) > 3) and H is not None and c[0] - a[0] >= 2 and (ins or (len(a) > 3 and q + 1 == len(P) - 1) or 2 in (a[3:] + c[3:])):
            rg = range(a[0] + 1, c[0])
            m = min(rg, key=lambda i: L[i]) if a[1] == 'H' else max(rg, key=lambda i: H[i])
            P.insert(q + 1, (m, 'L' if a[1] == 'H' else 'H', L[m] if a[1] == 'H' else H[m]))
            q += 1
            continue
        keep_a = len(a) > 3 or (len(c) <= 3 and ((a[2] >= c[2]) == (a[1] == 'H')))
        del P[q + 1 if keep_a else q]
        q = max(q - 1, 0)
    return P


def weekly_state(src):
    """주봉 등급(인터미디에이트·프라이머리·사이클) 계산 = 장기 일봉에만 달림 → 빌드가 한 번 세어 저장(data/w), 화면 '파동 옮기기'
    미리보기는 이 상태 + 화면 일봉으로 analyze_rest 만 다시 셈(브라우저 Pyodide)"""
    res, must, wint, wk = [], set(), None, {}
    W = weekly(src)
    if len(W) >= 100:
        H, L, C = [w['high'] for w in W], [w['low'] for w in W], [w['close'] for w in W]
        out = wk = weekly_count(H, L, C, [w['volume'] for w in W], [w['hc'] for w in W], [w['lc'] for w in W])
        for deg, legs in out.items():
            low = ORDER[ORDER.index(deg) + 1]
            hd_, ld_ = ('hcd', 'lcd') if CLOSE_SKEL else ('hd', 'ld')
            rows = [(W[x['e']][hd_ if x['up'] else ld_], (f"{sym(deg, x['xg'])}-{sym(low, x['k'])}" if x['k'] not in '5CE' else sym(deg, x['xg'])) if x.get('xg') else sym(deg, x['k']), int(x['live']),
                     W[x['s']][ld_ if x['up'] else hd_], int(x['up'])) + _extra(deg, x) for x in legs]
            res.append((deg, rows))
            for e, _, live, st, _, *_ in rows:
                must.add(st)
                if not live:
                    must.add(e)
            if deg == WEEK_DEG0:
                wint = [(x, r) for x, r in zip(legs, rows)]
    return {'res': res, 'must': must, 'wint': wint, 'wk': wk}


def state_dump(s):
    """weekly_state → JSON 용(wint 의 파동 = wk[WEEK_DEG0] 몇 번째)"""
    w0 = s['wk'].get(WEEK_DEG0, [])
    return {'res': [[d, [list(r) for r in rows]] for d, rows in s['res']], 'must': sorted(s['must']),
            'wint': None if s['wint'] is None else [[next(i for i, y in enumerate(w0) if y is x), list(r)] for x, r in s['wint']], 'wk': s['wk']}


def state_load(j):
    wk = j['wk']
    w0 = wk.get(WEEK_DEG0, [])
    return {'res': [(d, [tuple(r) for r in rows]) for d, rows in j['res']], 'must': set(j['must']),
            'wint': None if j['wint'] is None else [(w0[i], tuple(r)) for i, r in j['wint']], 'wk': wk}


def _unsym(deg, lab):
    imp, cor = DEG[deg]
    return str(imp.index(lab) + 1) if lab in imp else ('ABCDEXWYZ'[cor.index(lab)] if lab in cor else None)


def _snap_ext(res, daily):
    """극점 원칙(사용자 12/7): 일봉 창 안 프라이머리·사이클 경계 = 그 구간(앞·뒤 경계 사이) 일 종가 극점 — 주봉은 장중 고가·저가라
    두 꼭지가 비슷하면 종가 극점과 다른 날을 고를 수 있음(레인보우로보틱스 5/13 장중 97.9만 vs 2/26 종가 88만). 옮길 곳 = 한 단계 아래 등급의 같은 종류 경계"""
    lv = {d: [list(r) for r in rows] for d, rows in res}
    t0 = daily[0]['time']
    C = {b['time']: b['close'] for b in daily}
    tix = {b['time']: i for i, b in enumerate(daily)}
    def hx(d, hi):                                           # 꼭지 ±3봉 장중 극점(종가 1% 이내 동률 가림, TIE_X)
        i = tix[d]
        w = daily[max(0, i - 3):i + 4]
        return math.log(max(b['high'] for b in w)) if hi else math.log(max(min(b['low'] for b in w), 1e-9))
    for deg, low in (('프라이머리', '인터미디에이트'), ('사이클', '프라이머리')):
        R, Lw = lv.get(deg), lv.get(low)
        if not R or not Lw:
            continue
        cand = {(r[0], bool(r[4])) for r in Lw if r[0] in C and not r[2]}
        for q in range(len(R) - 1):
            a, b = R[q], R[q + 1]
            e = a[0]
            if e < t0 or e not in C or a[2] or a[3] < t0 and False:
                continue
            hi = bool(a[4])
            lo_t = a[3] if a[3] >= t0 else t0
            hi_t = b[0] if not b[2] else daily[-1]['time']
            pool = [d for d, h in cand if h == hi and lo_t < d < hi_t]
            if not pool:
                continue
            pool.append(e)
            sg = 1 if hi else -1
            best = e
            for d in pool:
                far = abs(tix[d] - tix[best]) > 6                # 장중 가림은 두 꼭지 창(±3봉)이 안 겹칠 때만(가까우면 종가)
                if d != best and (_beyond(math.log(C[d]), math.log(C[best]), hx(d, hi), hx(best, hi), sg) if far else sg * (C[d] - C[best]) > 0):
                    best = d
            if best != e and b[0] > best:
                a[0] = best
                b[3] = best
    return [(d, [tuple(r) for r in lv[d]]) for d, _ in res]


def _order_fix(res, daily):
    """마지막 순서 검사(사용자 12/7 전체 재검증): 프라이머리 한 파동 안 인터미디에이트는 그 파동의 첫 하위((1)·(A))부터 순서대로 —
    아니면(예: 주봉 ① 안 첫 인터미디에이트가 (3)) 자리 순서대로 다시 붙이고, 3대 규칙(일 종가)을 지킬 때만 적용"""
    lv = {d: [list(r) for r in rows] for d, rows in res}
    P, I = lv.get('프라이머리'), lv.get('인터미디에이트')
    if not P or not I:
        return res
    C = {b['time']: math.log(b['close']) for b in daily}
    for pr in P:
        pk = _unsym('프라이머리', pr[1])
        if pk is None or pk not in '1234B5' or (len(pr) > 5 and pr[5] == 2):
            continue
        pe = daily[-1]['time'] if pr[2] else pr[0]          # 진행 중 상위 = 오늘까지(상위 끝 = 지금까지 극점이라 그 뒤 하위도 안에 있음)
        ix = [i for i, r in enumerate(I) if r[3] >= pr[3] and r[0] <= pe and not (r[3] == pr[3] and r[0] == pe and not pr[2])]
        if not ix or I[ix[0]][3] != pr[3] or any(len(I[i]) > 5 and I[i][5] for i in ix):
            continue                                         # 창 앞에서 잘렸거나 안 나뉜(같은 파동) 하위는 그대로
        if any(ix[q + 1] != ix[q] + 1 for q in range(len(ix) - 1)):
            continue
        ks = ''.join(_unsym('인터미디에이트', I[i][1]) or '?' for i in ix)
        want = '12345' if pk in '135' else 'ABC'
        live = bool(pr[2])
        if ks == want or (live and want.startswith(ks)) or (pk in '24B' and ks in ('WXY', 'ABCDE')):
            continue
        if len(ix) > len(want) or (not live and len(ix) != len(want)):
            continue
        nk = want[:len(ix)]
        pts = [C.get(I[ix[0]][3])] + [C.get(I[i][0]) for i in ix]
        if None in pts:
            continue
        d = 1 if I[ix[0]][4] else -1
        v = [d * x for x in pts]
        done = [not I[i][2] for i in ix]
        ok = all((bool(I[i][4]) == (q % 2 == 0)) == (d > 0) for q, i in enumerate(ix))
        if nk[0] == '1':
            ok = ok and not (len(v) > 2 and done[1] and v[2] <= v[0]) and not (len(v) > 3 and done[2] and v[3] <= v[1]) \
                 and not (len(v) > 4 and done[3] and v[4] <= v[1]) and not (len(v) > 5 and done[4] and (v[5] <= v[3] or (v[3] - v[2] < v[1] - v[0] and v[3] - v[2] < v[5] - v[4])))
        else:
            ok = ok and not (len(v) > 2 and done[1] and abs(v[2] - v[1]) > 1.618 * abs(v[1] - v[0])) and not (len(v) > 3 and done[2] and v[3] <= v[1])
        M = lv.get('마이너') or []
        for i, k in zip(ix, nk):                             # 새 라벨과 그 안 마이너 구성이 맞아야(1·3·5 = 1~5, 2·4·B = A·B·C/W·X·Y, A·C = 둘 다)
            if not ok:
                break
            mk = ''.join((r[6] if len(r) > 6 and r[6] else _unsym('마이너', r[1]) or '?') for r in M
                         if r[3] >= I[i][3] and r[0] <= I[i][0] and not (len(r) > 6 and r[6] and r[1] not in '5CE'))
            if not mk or mk == (_unsym('인터미디에이트', I[i][1]) or ''):
                continue                                     # 안 나뉜 파동(같은 파동)
            fits = ('12345', 'ABC', 'WXY') if k in 'AC' else ('12345',) if k in '135' else ('ABC', 'WXY', 'ABCDE')
            if not any(z == mk or (I[i][2] and z.startswith(mk)) for z in fits):
                ok = False
        if ok:
            for i, k in zip(ix, nk):
                I[i][1] = sym('인터미디에이트', k)
    return [(d, [tuple(r) for r in lv[d]]) for d, _ in res]


def analyze(daily, long_daily=None, pins=None):
    return analyze_rest(daily, weekly_state(long_daily or daily), pins)


def analyze_rest(daily, ws, pins=None, _pm=0):
    """daily: 화면용 일봉(2년), long_daily: 주봉 계산용 장기 일봉(2000~, 없으면 daily).
    장기 자료가 있으면 주봉으로 인터미디에이트·프라이머리·사이클을 한 줄기로 세고, 그 경계를 일봉(마이너·마이뉴트)의
    경계로 강제(상위 경계 = 하위 경계), 마이너 라벨은 주봉 인터미디에이트 안에서 다시 붙임. 없으면 일봉 3등급.
    반환 ew = {'lv': [[등급, [[끝날짜, 표기, 진행중(0/1), 시작날짜, 고점끝(1)/저점끝(0)]...]]...],
              'cur': [[등급, 표기, 시작날짜]...]} (큰 등급 먼저).
    pins: 사용자 고정점(12/1) [[등급, 날짜, 표기, 고점끝(1)/저점끝(0)]...] — 그 날짜를 그 등급 파동 끝으로 강제하고 뒤는 같은 규칙으로 다시 셈,
    결과 'pin' = [[날짜, 1 표기대로·2 경계만·0 적용 못 함]...]"""
    ws0, ws = ws, copy.deepcopy(ws)                          # 다시 셀 때(고정점 다른 방법) 원래 상태로
    res, must, wint, wk = ws['res'], ws['must'], ws['wint'], ws['wk']
    tix0 = {b['time']: i for i, b in enumerate(daily or [])}
    pz, pk = [], []                                          # (봉, 고점, 값) · (봉, 등급, 라벨)
    for g, d_, lab, up in ([[SHIFT_IN.get(g, g)] + list(p[1:]) for p in (pins or []) for g in (p[0],)] if DEG_SHIFT else (pins or [])):                    # 표기 '-' = 제거점(그 날 이 등급 경계 없앰), '' = 추가점(그 날 경계 새로, 표기는 규칙대로) — 사용자 12/2
        b = tix0.get(d_)
        if b is None or g not in ('인터미디에이트', '마이너', '마이뉴트'):
            continue
        lab = lab.replace('(', '').replace(')', '')
        lab = {'①': '1', '②': '2', '③': '3', '④': '4', '⑤': '5', 'Ⓐ': 'A', 'Ⓑ': 'B', 'Ⓒ': 'C'}.get(lab, lab)
        if g in ('마이너', '마이뉴트') and '-' in lab[1:]:
            g, lab = g + '-', lab.split('-')[1]
        if lab != '-':
            pz.append((b, int(up), (daily[b]['close'] if CLOSE_SKEL else daily[b]['high' if up else 'low']), 2 if lab == '' else 1))
        pk.append((b, g, lab))
    if daily and len(daily) >= 60:
        H, L, C = [b['high'] for b in daily], [b['low'] for b in daily], [b['close'] for b in daily]
        Hr, Lr = H, L
        th = auto_th(H, L, C, 1.5, .02, .08)
        if CLOSE_SKEL:
            H = L = C                                        # 일봉 뼈대 = 종가(사용자 11/30: 전고점 돌파·새 파동은 종가로 판정, 장중만 넘으면 돌파 실패)
        n = len(daily)
        mi = sorted({i for i, b in enumerate(daily) if b['time'] in must and 0 < i < n - 1} | {b for b, *_ in pz if 0 < b < n - 1})
        out = count_all(H, L, C, th, DAILY_DEG[:2] if wint else DAILY_DEG, mi, V=[b.get('volume') or 0 for b in daily], enf=not wint)   # 주봉이 있으면 마이너 라벨이 바뀐 뒤 아래에서 강제
        lo = DAILY_DEG[1]
        if wint and lo in out:
            tix = {b['time']: i for i, b in enumerate(daily)}
            par = []
            for wi, (x, (e, _, live, st, _, *_)) in enumerate(wint):
                ei = n - 1 if live else tix.get(e, -1 if e < daily[0]['time'] else None)
                si = tix.get(st, -1 if st < daily[0]['time'] else None)
                if ei is None or si is None or ei < 0:
                    continue
                par.append(dict(x, s=si, e=ei, wi=wi))
            if REGROUP:
                regroup(par, out[lo], out.get(DAILY_DEG[0]))
            relabel(par, out[lo])                            # 주봉 인터미디에이트 → 일봉 마이너
            if ENFORCE:
                enforce(par, out[lo])
            if REGROUP:
                regroup(out[lo], out.get(DAILY_DEG[0], []))
            relabel(out[lo], out.get(DAILY_DEG[0], []))      # → 마이뉴트
            if ENFORCE and DAILY_DEG[0] in out:
                enforce(out[lo], out[DAILY_DEG[0]])
        zz = zigzag(H, L, th * UNIT_K)                     # 다시 세기 단위 다리 = 마이너(1일~1주) 크기
        if pz:
            zz = _pin_zz(zz, pz, H, L, ins=_pm == 1)
        units = [{'s': a[0], 'e': b_[0], 'k': '', 'up': a[1] == 'L', 'pa': math.log(a[2]), 'pb': math.log(b_[2]), 'ca': math.log(C[a[0]]), 'cb': math.log(C[b_[0]]),
                  'm': 1, 'live': j == len(zz) - 2} for j, (a, b_) in enumerate(zip(zz, zz[1:]))]
        for j, u in enumerate(units):                        # 꼭지 장중 극점(±3봉, 이웃 꼭지 사이) — 종가 1% 이내 동률 가림용
            e_ = u['e']
            a_, z_ = max(u['s'] + 1, e_ - 3), min(e_ + 3, units[j + 1]['e'] - 1 if j + 1 < len(units) else n - 1)
            w_ = range(min(a_, e_), max(z_, e_) + 1)
            u['hx'] = math.log(max(Hr[x] for x in w_)) if u['up'] else math.log(max(min(Lr[x] for x in w_), 1e-9))
        if units:
            units[-1]['now'] = math.log(C[-1])
        if VIS_ABC and lo in out:
            P_ = par if wint else out.get(DAILY_DEG[2])
            if P_:
                tr = None
                if TAIL_FULL:
                    cyc = wk.get(WEEKLY_DEG[-1]) or []
                    bear = bool(cyc) and cyc[-1]['live'] and not cyc[-1]['up'] and cyc[-1]['k'] in '135'   # 긴 사이클 = 하락장
                    tr = _tail_full(P_, out[lo], out.get(DAILY_DEG[0]), units, bear=bear, pins=pk, closes=C)
                if tr is None and TAIL_ABC:
                    tr = tail_abc(P_, out[lo], out.get(DAILY_DEG[0]), units)
                done = vis_abc(P_[:max(tr[0], 0)], out[lo], out.get(DAILY_DEG[0]), trailing=False) if tr else vis_abc(P_, out[lo], out.get(DAILY_DEG[0]))
                if wint:
                    if tr:
                        _tail_rows(res, par, daily, *tr, prim=wk.get(WEEKLY_DEG[0], []), wint=wint)
                        if DEG_SHIFT:
                            _up_cycle(res, daily, daily[tr[1][0][0][0]['s']]['time'])
                    for r in done:
                        _merge_rows(res, wint, par, *r, prim=wk.get(WEEKLY_DEG[0], []))
                else:
                    if tr:
                        X = tr[2] or {'k': '', 'up': False, 'pa': 0.0, 'e': tr[1][0][0][0]['s']}
                        ks = _block_keys(X, tr[1], P_[:max(tr[0], 0)], ())
                        if X.get('cut'):
                            P_[tr[0]] = dict(P_[tr[0]], e=X['e'], live=False)
                        P_[max(tr[0], -1) + 1:] = [dict(_merge(b, [len(b)])[0], k=k or 'A', hide=1 if k is None else 0, m=len(b)) for (b, _), k in zip(tr[1], ks)]
                        for x in P_:
                            if not x.get('hide'):
                                x.pop('hide', None)
                    for r in done:
                        _merge_par(P_, *r)
        if SUBDIV and not DEG_SHIFT and wint and lo in out and DAILY_DEG[0] in out:
            subdivide(out[lo], out[DAILY_DEG[0]], units)     # 마이뉴트가 마이너와 같으면(안 쪼개짐) 지그재그 다리로 다시 나눔
        for deg, legs in out.items():
            res.append((deg, [(daily[x['e']]['time'], sym(deg, x['k']), int(x['live']), daily[x['s']]['time'], int(x['up'])) + _extra(deg, x) for x in legs]))
    if not MINUTE_OUT and not DEG_SHIFT:
        res = [x for x in res if x[0] != '마이뉴트']        # 마이뉴트 = 하루 미만(사용자 11/30) → 일봉으로는 안 셈(계산 안에서만 단위 다리로 씀)
    res.sort(key=lambda x: ORDER.index(x[0]))
    if SNAP_EXT:
        res = _snap_ext(res, daily)
    if ORDER_FIX:
        res = _order_fix(res, daily)
    if DEG_SHIFT:                                            # 내보낼 이름 = 한 단계 위(주봉 사이클은 안 내보냄), 표기도 그 등급 기호로
        def _re(deg, r):
            nd = SHIFT_OUT[deg]
            r = list(r)
            k = _unsym(deg, r[1])
            if k:
                r[1] = sym(nd, k)
            if len(r) > 6 and r[6]:
                k6 = _unsym(deg, r[6])
                if k6:
                    r[6] = sym(nd, k6)
            return tuple(r)
        res = [(SHIFT_OUT[deg], [_re(deg, r) for r in legs]) for deg, legs in res if SHIFT_OUT.get(deg)]
    cur = [[deg, (legs[-1][6] if legs[-1][1] in '5CE' else f"{legs[-1][6]}-{legs[-1][1]}") if len(legs[-1]) > 6 else legs[-1][1], legs[-1][3]] for deg, legs in res if legs and legs[-1][2] and not (len(legs[-1]) > 5 and legs[-1][5] == 2)]   # 숨긴(원칙대로 못 붙인) 라벨은 요약·목록에 안 씀
    ew = {'lv': [[deg, [list(x) for x in legs]] for deg, legs in res], 'cur': cur}
    if pins:
        lv = dict(res)
        st = []
        for g, d_, lab, up in pins:
            rows = [r for r in lv.get(g, []) if r[0] == d_ and not r[2]]
            disp = lambda r: ((r[6] if r[1] in '5CE' else f"{r[6]}-{r[1]}") if len(r) > 6 else r[1])
            if lab == '-':
                st.append([g, d_, 0 if rows else 1])         # 제거점: 그 날 끝나는 파동이 없어졌으면 적용
            else:
                st.append([g, d_, 1 if any(disp(r) == lab for r in rows) or (lab == '' and rows) else 2 if rows else 0])
        ew['pin'] = st
        if not any(x[2] for x in st):                        # 하나도 적용 못 함: 사이 극점을 넣어 다시 → 그래도 안 되면 고정점 없이 센 결과
            if _pm == 0:
                return analyze_rest(daily, ws0, pins, 1)
            ew = analyze_rest(daily, ws0)
            ew['pin'] = st
    return ew
