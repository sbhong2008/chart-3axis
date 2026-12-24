"""엘리엇 원칙 검사기(빌드용) — research/ew_check.py 와 같은 규칙, 종목 하나의 ew.lv 를 일 종가로 검사해 위반 목록을 돌려줌.
화면 '규칙 위반' 표시용(사용자 12/12: 위반을 숨기지 않고 해당 파동 구간에 표시). 반환: [[종류, 등급, 시작, 끝, 설명], ...]"""
import math

DEG = ['사이클', '프라이머리', '인터미디에이트', '마이너']
NEXT = {'1': '2', '2': '3', '3': '4', '4': '5', 'A': 'B', 'B': 'C', 'C': 'D', 'D': 'E', 'W': 'X', 'X': 'Y', 'Y': 'X'}   # 삼중 콤보 W·X·Y·X·Z: Y 다음 X, 그 X 다음 Z 는 아래에서
_CM = {'I': '1', 'II': '2', 'III': '3', 'IV': '4', 'V': '5', '①': '1', '②': '2', '③': '3', '④': '4', '⑤': '5',
       'Ⓐ': 'A', 'Ⓑ': 'B', 'Ⓒ': 'C', 'Ⓓ': 'D', 'Ⓔ': 'E', 'Ⓦ': 'W', 'Ⓧ': 'X', 'Ⓨ': 'Y', 'Ⓩ': 'Z'}


def core(l):
    l = l.strip('()')
    return _CM.get(l, l)


def check(lv_rows, t, c):
    out = []
    ix = {d: i for i, d in enumerate(t)}
    lv = dict((g, r) for g, r in lv_rows)
    ci = ix.get

    def lg(d):
        i = ci(d)
        return math.log(c[i]) if i is not None else None

    def flag(k, g, s, e, msg):
        out.append([k, g, s, e, msg])

    def _path(r):
        return [p for p in str(r[6]).split('-') if p] if len(r) > 6 and r[6] else []

    def build(rows, dep):
        """같은 등급 행들 → 파동 순서. 연장 표기 행(7번째 값 = 속한 파동 경로 'Ⓐ-①', 엔진 v2 다단 연장)은 경로 dep 번째 글자로 묶어
        한 파동(lab = 그 글자, sub = 안 행 전부, kids = 한 단계 안 순서)으로"""
        res = []
        for r in rows:
            e, lab, live, st, up = r[:5]
            p = _path(r)
            if len(p) > dep:
                key = p[dep]
                nk = core(p[dep + 1] if len(p) > dep + 1 else lab)
                o = res[-1] if res and res[-1].get('xg') else None
                if o and o['lab'] == key and not (nk in ('1', 'A', 'W') and o['nk'] != nk):
                    o['e'] = e; o['live'] = live; o['rows'].append(r); o['nk'] = nk     # 방향 = 첫 마디(1·A·W) 방향
                    continue
                res.append({'s': st, 'e': e, 'lab': key, 'live': live, 'up': up, 'xg': key, 'rows': [r], 'dup': 0, 'nk': nk})
                continue
            res.append({'s': st, 'e': e, 'lab': lab, 'live': live, 'up': up, 'dup': r[5] if len(r) > 5 else 0, 'sub': []})
        for o in res:
            if o.get('xg'):
                o['sub'] = o.pop('rows')
                o['kids'] = build(o['sub'], dep + 1)
        return res

    def legs(g):
        return build(lv.get(g) or [], 0)

    THREE = ('ABC', 'WXY', 'WXYXZ')

    def comp_ok(ku, ks, live):
        full = ('12345',) if ku in '135' else (('12345', 'ABC', 'WXY') if ku in 'AC' else ('ABC', 'ABCDE', 'WXY', 'WXYXZ'))
        return ks in full or (live and any(z.startswith(ks) for z in full))

    def diag_ids(seq, ksf):
        """형제 순서에서 1·2·3·4·5 가 이어지고 1·3·5 안이 모두 3파 구조(지그재그·콤보)면 대각 삼각형(3-3-3-3-3) → 1·3·5 의 3파 구성 허용"""
        ok = set()
        keys = [core(x['lab']) for x in seq]
        for i in range(len(seq)):
            if keys[i] != '1':
                continue
            run = seq[i:i + 5]
            if ''.join(keys[i:i + 5]) != '12345'[:len(run)]:
                continue
            ins = [ksf(run[j]) for j in (0, 2, 4) if j < len(run)]
            if any(ins) and all(k is None or k in THREE or (run[-1]['live'] and any(z.startswith(k) for z in THREE)) for k in ins):   # None = 안 구조 모름(통과)
                ok |= {id(x) for x in run}
        return ok

    def units(nodes):
        """연장 묶음을 풀어 실제 마디(행)들로"""
        for x in nodes:
            if x.get('kids'):
                yield from units(x['kids'])
            else:
                yield x

    def ext_check(g, nodes):
        """연장 파동 안(같은 등급 마디) 순서·구성"""
        kf = lambda U: ''.join(core(x['lab']) for x in U['kids']) if U.get('kids') else None
        dg = diag_ids(nodes, kf)
        for U in nodes:
            if not U.get('kids'):
                continue
            ks, ku = kf(U), core(U['lab'])
            if not comp_ok(ku, ks, U['live']) and not (id(U) in dg and ku in '135'):
                flag('연장 구성', g, U['s'], U['e'], f"{U['lab']} 연장 안 {ks}")
            ext_check(g, U['kids'])

    L = {g: legs(g) for g in DEG}
    for g in DEG:
        ext_check(g, L[g])
    for gi, g in enumerate(DEG):
        Lg = L[g]
        up_ = L[DEG[gi - 1]] if gi else []

        def par(x):
            for U in up_:
                if U['s'] <= x['s'] and x['e'] <= U['e']:
                    return id(U)
            return None
        for a, b in zip(Lg, Lg[1:]):
            ka, kb = core(a['lab']), core(b['lab'])
            if a['dup'] or b['dup']:
                continue
            if gi and par(a) != par(b):
                continue
            if not (NEXT.get(ka) == kb or (ka, kb) == ('X', 'Z') or (ka in ('5', 'C', 'E', 'Y', 'Z') and kb in ('1', 'A', 'W'))):
                flag('순서', g, a['s'], b['e'], f"{a['lab']} 다음 {b['lab']}")
        for x in Lg:
            i0, i1 = ci(x['s']), ci(x['e'])
            if i0 is None or i1 is None or i1 <= i0 or i0 <= 3:
                continue
            seg = c[i0:i1 + 1]
            if (c[i1] > c[i0]) != bool(x['up']):
                flag('방향', g, x['s'], x['e'], f"{x['lab']} 표기 방향과 가격 방향이 반대")
            elif not x['live'] and not x['dup']:
                ext = max(seg) if x['up'] else min(seg)
                if abs(c[i1] - ext) / ext > 0.005:
                    flag('끝 극점 아님', g, x['s'], x['e'], f"{x['lab']} 끝 종가 {c[i1]:g}, 구간 극점 {ext:g}")
        if gi == len(DEG) - 1:
            continue
        sub = DEG[gi + 1]
        UL = list(units(Lg))
        bnd = {x['s'] for x in UL if ci(x['s']) and ci(x['s']) > 3}
        for x in L[sub]:
            if any(x['s'] < b_ < x['e'] for b_ in bnd):
                flag('경계 가로지름', sub, x['s'], x['e'], f"{x['lab']} 가 {g} 경계를 가로지름")
        kidsf = lambda U: [x for x in L[sub] if x['s'] >= U['s'] and x['e'] <= U['e'] and not (x['s'] == U['s'] and x['e'] == U['e'])]
        dg = diag_ids(UL, lambda U: ''.join(core(x['lab']) for x in kidsf(U)) or None)
        for U in UL:
            if U['dup'] == 2:
                continue
            kids = kidsf(U)
            if not kids or ci(U['s']) is None or ci(U['s']) <= 3:
                continue
            ks = ''.join(core(x['lab']) for x in kids)
            ku = core(U['lab'])
            good = comp_ok(ku, ks, U['live']) or (id(U) in dg and ku in '135')
            if not good:
                flag('하위 구성', sub, U['s'], U['e'], f"{g} {U['lab']} 안 {sub} {ks}")
            kl = [(lg(x['s']), lg(x['e'])) for x in kids]
            if any(a is None or b is None for a, b in kl):
                continue
            if ks.startswith('12'):
                sg = 1 if kids[0]['up'] else -1
                p0, p1 = kl[0][0], kl[0][1]
                if len(kl) > 1 and (kl[1][1] - p0) * sg <= 0:
                    flag('2파가 1파 시작 침범', sub, kids[1]['s'], kids[1]['e'], f"{U['lab']} 안 2파(일 종가)")
                if len(ks) >= 5 and ks[:5] == '12345':
                    ln = [abs(kl[i][1] - kl[i][0]) for i in (0, 2, 4)]
                    if not kids[4]['live'] and ln[1] < min(ln[0], ln[2]):
                        flag('3파 최단', sub, U['s'], U['e'], f"{U['lab']} 안 3파가 1·3·5 중 가장 짧음")
                    if (kl[3][1] - p1) * sg <= 0:
                        flag('4파가 1파 영역', sub, kids[3]['s'], kids[3]['e'], f"{U['lab']} 안 4파가 1파 끝을 넘음")
                    if not kids[4]['live'] and (kl[4][1] - kl[2][1]) * sg <= 0:
                        flag('5파 미달', sub, kids[4]['s'], kids[4]['e'], f"{U['lab']} 안 5파가 3파 끝을 못 넘음")   # 엔진은 규칙 완화 해석에서만 허용(12/20)
                if len(kids) >= 4 and ks[:4] == '1234':
                    cr = min(abs(kl[i][1] - kl[i][0]) for i in (1, 3) if i < len(kl) and not kids[i]['live'])
                    for i in (0, 2, 4):
                        if i >= len(kids):
                            continue
                        for r in kids[i]['sub']:
                            if bool(r[4]) != bool(kids[i]['up']):
                                a, b = lg(r[3]), lg(r[0])
                                if a is not None and b is not None and abs(b - a) > cr * 1.1:
                                    flag('등급 비례', sub, r[3], r[0], f"{U['lab']} 안 {kids[i]['lab']} 하위 되돌림이 2·4파보다 큼")
            if ks[:3] == 'ABC' and len(kids) >= 3 and not kids[2]['live']:
                sg = 1 if kids[0]['up'] else -1
                a = kl[0][1] - kl[0][0]
                b = kl[1][1] - kl[1][0]
                # 플랫(B = A 의 90~161.8%)은 엔진처럼 C 가 A 끝에서 A 길이의 10% 안이면 통과, 지그재그는 A 끝을 넘어야 함(12/20 엔진과 맞춤)
                tol = 0.1 * abs(a) if 0.9 * abs(a) <= abs(b) <= 1.618 * abs(a) else 0.0
                if (kl[2][1] - kl[0][1]) * sg <= -tol:
                    flag('C 절단', sub, U['s'], U['e'], f"{U['lab']} 안 C 가 A 끝을 못 넘음")
                if abs(b) > 1.618 * abs(a):
                    flag('B 과대', sub, U['s'], U['e'], f"{U['lab']} 안 B/A {abs(b) / abs(a):.2f}")
                if sub == '마이너':
                    st = [kids[i].get('xg') and ''.join(core(r[1]) for r in kids[i]['sub']) for i in range(3)]
                    if st[0] and st[2] and st[0].startswith('ABC') and st[2].startswith('ABC') and len(st[2]) == 3:
                        flag('3-3-3인데 ABC', sub, U['s'], U['e'], f"{U['lab']} 안 A·C 가 모두 a·b·c")
    return out
