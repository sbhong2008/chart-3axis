"""매일 데이터 빌드: 주요 지수 + 국내(KOSPI·KOSDAQ 보통주) + 미국(S&P500 + 나스닥 유동성 상위 + 주요 ETF) → 정적 JSON.

사용: python3 build.py [--out site] [--limit N] [--markets KR,US] [--days 730]
출력:
  site/                      web/ 의 앱 파일 복사본
  site/data/universe.json    검색·홈·섹터 목록용 (종목별 마지막 날 지표 요약)
  site/data/validation.json  일일 검증: 데이터 품질 + 신호·국면별 이후 수익률·적중률
  site/data/p/<IX|KR|US|SEC>/<id>.json   일봉 (t,o,h,l,c,v[,sr=공매도 비중%])
키·로그인 불필요(FinanceDataReader·yfinance·FINRA 무료 소스).
국내 공매도는 KRX 로그인이 필요 → 환경변수 KRX_ID·KRX_PW(GitHub Secrets)가 있을 때만 pykrx 로 수집.
"""
import argparse, datetime as dt, json, math, os, re, shutil, sys, time
import urllib.request
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from zoneinfo import ZoneInfo

import FinanceDataReader as fdr
import pandas as pd
import yfinance as yf

from indicators import summary, forward_stats, BULL, BEAR
import elliott
import oneil
import cpat
import ewcheck

HERE = os.path.dirname(os.path.abspath(__file__))


def _die_with_parent():
    """워커 초기화: 빌드가 강제 종료되면 워커도 스스로 끝남(남아서 메모리를 차지하지 않게)"""
    import multiprocessing as mp
    import threading

    def watch():
        mp.parent_process().join()
        os._exit(1)
    threading.Thread(target=watch, daemon=True).start()


# ---------- 주요 지표 (홈 화면) ----------
# (키, 소스, 심볼, 이름, 그룹)  소스: fdr = FinanceDataReader, yf = yfinance
INDICES = [
    ('KS11', 'fdr', 'KS11', 'KOSPI', '한국'), ('KQ11', 'fdr', 'KQ11', 'KOSDAQ', '한국'), ('KS200', 'fdr', 'KS200', 'KOSPI200', '한국'),
    ('USDKRW', 'yf', 'KRW=X', '원/달러 환율', '한국'),
    ('GSPC', 'yf', '^GSPC', 'S&P500', '미국'), ('IXIC', 'yf', '^IXIC', '나스닥 종합', '미국'), ('DJI', 'yf', '^DJI', '다우존스', '미국'),
    ('RUT', 'yf', '^RUT', '러셀2000', '미국'), ('SOX', 'yf', '^SOX', '필라델피아 반도체', '미국'),
    ('N225', 'yf', '^N225', '닛케이225', '일본'), ('TOPIX', 'yf', '1306.T', 'TOPIX (ETF 1306)', '일본'), ('USDJPY', 'yf', 'JPY=X', '엔/달러 환율', '일본'),
    ('SSE', 'yf', '000001.SS', '상해종합', '중국'), ('SZSE', 'yf', '399001.SZ', '심천성분', '중국'), ('HSI', 'yf', '^HSI', '항셍', '중국'),
    ('HSCE', 'yf', '^HSCE', '항셍 H주(HSCEI)', '중국'),
    ('ACWI', 'yf', 'ACWI', 'MSCI 전세계(ACWI ETF)', '글로벌'), ('SX5E', 'yf', '^STOXX50E', '유로스톡스50', '글로벌'),
    ('DAX', 'yf', '^GDAXI', '독일 DAX', '글로벌'), ('VIX', 'yf', '^VIX', 'VIX 변동성', '글로벌'), ('DXY', 'yf', 'DX-Y.NYB', '달러인덱스', '글로벌'),
    ('TNX', 'yf', '^TNX', '미국 10년 금리', '글로벌'), ('GOLD', 'yf', 'GC=F', '금 선물', '글로벌'), ('GLD', 'yf', 'GLD', '금 현물(GLD ETF)', '글로벌'),
    ('WTI', 'yf', 'CL=F', 'WTI 원유', '글로벌'),
    ('BTC', 'yf', 'BTC-USD', '비트코인', '글로벌'),
]

# ---------- 국내 업종 → 대표 섹터 ----------
# 1순위: 네이버 증권 업종 79개(WICS 계열, 로그인 불필요). 2026-11 FinanceDataReader KRX-DESC 의 Industry 가 전부 비게 되어 교체
NAVER_SECTOR = {  # 네이버 업종 → 대표 섹터
    '반도체': ['반도체와반도체장비'],
    '2차전지': ['전기제품'],
    'IT하드웨어·부품': ['전자장비와기기', '전자제품', '디스플레이장비및부품', '디스플레이패널', '컴퓨터와주변기기', '사무용전자제품', '통신장비', '핸드셋'],
    '소프트웨어·인터넷': ['소프트웨어', 'IT서비스', '양방향미디어와서비스', '게임엔터테인먼트'],
    '통신': ['다각화된통신서비스', '무선통신서비스'],
    '미디어·엔터': ['방송과엔터테인먼트', '광고', '출판'],
    '바이오·제약': ['제약', '생물공학', '생명과학도구및서비스'],
    '의료기기·헬스케어': ['건강관리장비와용품', '건강관리기술', '건강관리업체및서비스'],
    '금융': ['은행', '증권', '생명보험', '손해보험', '카드', '기타금융', '창업투자', '부동산'],
    '건설·건자재': ['건설', '건축자재', '건축제품'],
    '유틸리티': ['전기유틸리티', '가스유틸리티', '복합유틸리티'],
    '전력기기·전기장비': ['전기장비'],
    '기계': ['기계'],
    '조선': ['조선'],
    '방산·항공우주': ['우주항공과국방'],
    '자동차': ['자동차', '자동차부품'],
    '정유·에너지': ['석유와가스', '에너지장비및서비스'],
    '화학': ['화학', '포장재', '종이와목재'],
    '철강·금속': ['철강', '비철금속'],
    '화장품': ['화장품'],
    '음식료': ['식품', '음료', '담배'],
    '섬유·의류': ['섬유,의류,신발,호화품'],
    '운송·물류': ['도로와철도운송', '해운사', '항공사', '항공화물운송과물류', '운송인프라'],
    '유통·소비재': ['판매업체', '무역회사와판매업체', '전문소매', '백화점과일반상점', '인터넷과카탈로그소매', '식품과기본식료품소매',
                 '호텔,레스토랑,레저', '레저용장비와제품', '가정용품', '가정용기기와용품', '가구', '문구류', '다각화된소비자서비스', '상업서비스와공급품'],
    '교육': ['교육서비스'],
    '지주·복합': ['복합기업'],
}
NAVER_INV = {n: sec for sec, ns in NAVER_SECTOR.items() for n in ns}
NAVER_API = 'https://m.stock.naver.com/api/stocks/industry'


def naver_industry():
    """네이버 업종 79개와 소속 종목 → {종목코드: 업종명}. 실패 시 빈 사전(→ KSIC 규칙으로 대체)."""
    def get(url):
        for k in range(3):
            try:
                req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
                return json.load(urllib.request.urlopen(req, timeout=20))
            except Exception as e:
                err = e; time.sleep(1 + k)
        raise err
    out = {}
    try:
        for g in get(f'{NAVER_API}?page=1&pageSize=100')['groups']:
            p = 1
            while True:
                r = get(f"{NAVER_API}/{g['no']}?page={p}&pageSize=100")
                for x in r['stocks']:
                    out[x['itemCode']] = g['name']
                if p * 100 >= r['totalCount']:
                    break
                p += 1
    except Exception as e:
        log('네이버 업종 실패 → KSIC 규칙 사용', e)
    return out


# 2순위(대체): KSIC 158개 → 대표 섹터 (FinanceDataReader Industry 가 다시 채워지면 사용)
KR_SECTOR_RULES = [
    ('반도체', ['반도체']),
    ('2차전지', ['이차전지']),
    ('방산·항공우주', ['무기 및 총포탄', '항공기']),
    ('조선', ['선박']),
    ('자동차', ['자동차']),
    ('IT하드웨어·부품', ['전자부품', '컴퓨터 및 주변장치', '통신 및 방송 장비', '영상 및 음향기기', '마그네틱', '측정, 시험', '사진장비', '전구 및 조명']),
    ('소프트웨어·인터넷', ['소프트웨어', '컴퓨터 프로그래밍', '자료처리', '기타 정보 서비스']),
    ('통신', ['전기 통신업']),
    ('미디어·엔터', ['영화', '방송', '오디오물', '영상·오디오', '창작 및 예술', '광고업', '서적', '기록매체', '유원지', '스포츠 서비스']),
    ('바이오·제약', ['의약품', '기초 의약물질', '자연과학 및 공학 연구개발업']),
    ('의료기기·헬스케어', ['의료용 기기', '의료용품']),
    ('금융', ['은행', '보험', '금융', '신탁업']),
    ('건설·건자재', ['건설업', '공사업', '건축기술', '시멘트', '유리', '내화', '기타 비금속', '건축자재', '나무제품', '제재', '가구 제조']),
    ('유틸리티', ['전기업', '연료용 가스', '증기, 냉']),
    ('전력기기·전기장비', ['전동기', '절연선', '기타 전기장비']),
    ('기계', ['기계 제조업', '기계장비', '산업용 기계 및 장비 임대', '구조용 금속', '그외 기타 운송장비']),
    ('정유·에너지', ['석유 정제', '연료 소매']),
    ('화학', ['화학', '합성고무', '플라스틱', '고무제품', '비료']),
    ('철강·금속', ['철강', '비철금속', '금속 주조', '금속 가공', '해체, 선별']),
    ('음식료', ['식품', '음료', '곡물', '과실', '도축', '수산물', '떡, 빵', '도시락', '동·식물성', '사료', '담배 제조', '어로', '작물', '음·식료품']),
    ('섬유·의류', ['섬유', '의복', '봉제', '편조', '방적', '직물', '신발', '가죽']),
    ('운송·물류', ['운송업', '운송관련', '운송장비 임대', '항공 여객', '해상 운송', '도로 화물']),
    ('유통·소비재', ['소매업', '도매업', '상품 중개', '숙박', '여행사', '가정용 기기', '악기', '운동 및 경기용구', '귀금속', '개인 및 가정용품', '그외 기타 개인']),
    ('교육', ['교육', '학원', '교습']),
]


# 업종 코드(KSIC)가 실제 사업과 다르게 잡히는 대표 종목 보정 (지주사·장비·소재 등). 코드→이름은 2026-11-24 확인
KR_SECTOR_OVERRIDE = {
    '005930': '반도체', '042700': '반도체', '403870': '반도체', '039030': '반도체', '240810': '반도체', '036930': '반도체',
    '058470': '반도체', '095340': '반도체', '357780': '반도체', '005290': '반도체', '084370': '반도체', '319660': '반도체',
    '086520': '2차전지', '009540': '조선', '034020': '전력기기·전기장비', '064350': '방산·항공우주', '028260': '건설·건자재',
    '003670': '2차전지',
}


def kr_sector(ind):
    if not isinstance(ind, str):
        return '기타'
    for name, kws in KR_SECTOR_RULES:
        if any(k in ind for k in kws):
            return name
    return '기타'


US_SECTOR_KO = {
    'Information Technology': '정보기술', 'Health Care': '헬스케어', 'Financials': '금융',
    'Consumer Discretionary': '경기소비재', 'Communication Services': '커뮤니케이션', 'Industrials': '산업재',
    'Consumer Staples': '필수소비재', 'Energy': '에너지', 'Utilities': '유틸리티', 'Real Estate': '부동산',
    'Materials': '소재',
}
# 나스닥 목록(한글 업종) → GICS 한글 섹터 (순서대로 첫 일치)
NQ_RULES = [
    ('유틸리티', ['유틸리티', '민자 발전']),
    ('필수소비재', ['식품', '음료', '담배', '개인 생활', '증류주', '할인점', '가정용 제품', '농업']),
    ('부동산', ['REIT', '부동산']),
    ('헬스케어', ['생명 공학', '제약', '의료', '의약품']),
    ('정보기술', ['반도체', '소프트웨어', 'IT 서비스', '전자 장비', '통신 및 네트워킹', '컴퓨터 하드웨어', '통합 하드웨어', '전화 및 소형', '사무기기']),
    ('커뮤니케이션', ['온라인 서비스', '광고', '방송', '엔터테인먼트', '통신 서비스', '출판']),
    ('에너지', ['오일', '석탄', '우라늄', '재생 가능']),
    ('소재', ['화학', '금속', '채굴', '알루미늄', '철 및 강철', '종이', '포장', '용기', '임업', '건설 자재', '농화학']),
    ('금융', ['은행', '보험', '투자', '금융', '대출', '핀테크', '블록 체인', '중개']),
    ('산업재', ['기계', '항공우주', '건설 및 엔지니어링', '경영 지원', '물류', '운송', '항공사', '항만', '공항', '고용', '전기 부품',
              '중전기', '중장비', '환경 서비스', '비즈니스 지원', '상업 인쇄', '전문 정보', '다각적 산업']),
    ('경기소비재', ['레스토랑', '소매', '자동차', '의류', '호텔', '여가', '오락', '카지노', '가정용', '가전', '장난감', '주택', '제화',
                '직물', '교육', '개인 서비스', '백화점', '타이어', '소비재 대기업']),
]
NQ_EXCLUDE = {'투자 지주 회사', '폐쇄형 펀드', '영국 투자 신탁'}
NQ_MIN_TV, NQ_MIN_PX = 30e6, 5  # 나스닥 추가 종목: 20일 평균 거래대금 3천만 달러 이상, 주가 5달러 이상

US_ETF = {
    'SPY': 'S&P500 ETF', 'QQQ': '나스닥100 ETF', 'DIA': '다우30 ETF', 'IWM': '러셀2000 ETF',
    'SOXX': '반도체 ETF(SOXX)', 'SMH': '반도체 ETF(SMH)', 'TLT': '미국 장기국채 ETF', 'GLD': '금 ETF',
    'XLK': '정보기술 섹터 ETF', 'XLV': '헬스케어 섹터 ETF', 'XLF': '금융 섹터 ETF', 'XLY': '경기소비재 섹터 ETF',
    'XLC': '커뮤니케이션 섹터 ETF', 'XLI': '산업재 섹터 ETF', 'XLP': '필수소비재 섹터 ETF', 'XLE': '에너지 섹터 ETF',
    'XLU': '유틸리티 섹터 ETF', 'XLRE': '부동산 섹터 ETF', 'XLB': '소재 섹터 ETF',
}


def log(*a):
    print(time.strftime('%H:%M:%S'), *a, flush=True)


def to_bars(df):
    """DataFrame(Open,High,Low,Close,Volume) → bars, 결측·0 가격 보정."""
    out = []
    for idx, r in df.iterrows():
        g = lambda k: r[k] if k in r.index else None
        o, h, l, c, v = g('Open'), g('High'), g('Low'), g('Close'), g('Volume')
        bad = lambda x: x is None or (isinstance(x, float) and math.isnan(x))
        if bad(c) or c <= 0:
            continue
        o = c if bad(o) or o <= 0 else o
        h = max(o, c) if bad(h) or h <= 0 else h
        l = min(o, c) if bad(l) or l <= 0 else l
        v = 0 if bad(v) else v
        out.append({'time': idx.strftime('%Y-%m-%d'), 'open': float(o), 'high': float(max(h, o, c)),
                    'low': float(min(l, o, c)), 'close': float(c), 'volume': float(v)})
    return out


# ---------- 종목 목록 ----------
def prev_items(pre):
    """배포된 직전 universe.json 의 항목(id 앞머리 pre) — 자료원 목록이 막힐 때 대체"""
    req = urllib.request.Request(SITE_URL + 'data/universe.json', headers={'User-Agent': 'Mozilla/5.0'})
    return [x for x in json.loads(urllib.request.urlopen(req, timeout=60).read())['items'] if x['id'].startswith(pre)]


def kr_universe():
    d = None
    for i in range(3):
        try:
            d = fdr.StockListing('KRX-DESC')
            break
        except Exception as e:
            log(f'국내 목록(KRX-DESC) 실패 {i + 1}/3', e)
            time.sleep(20 * (i + 1))
    if d is None:                                            # 12/2: FDR KRX 목록 404 → 배포된 직전 목록(종목·시장·섹터·시가총액)으로 대체
        out = [{'id': x['id'], 'n': x['n'], 'm': x['m'], 's': x['s'], 'ind': x.get('ind', ''), 'mc': x.get('mc', 0)} for x in prev_items('KR:')]
        log(f'국내 목록 = 배포된 직전 목록 {len(out)}개로 대체(신규 상장 미반영)')
        if not out:
            raise RuntimeError('국내 목록 없음')
        return out
    d = d[d['Market'].isin(['KOSPI', 'KOSDAQ', 'KOSDAQ GLOBAL'])]
    d = d[(d['Code'].str[-1] == '0') & ~d['Name'].str.contains('스팩')]  # 보통주, 스팩 제외
    try:
        mc = dict(zip(*fdr.StockListing('KRX')[['Code', 'Marcap']].values.T))
    except Exception as e:
        log('시가총액 실패', e); mc = {}
    nav = naver_industry()
    out = [{'id': f"KR:{r.Code}", 'n': r.Name, 'm': 'KOSPI' if r.Market == 'KOSPI' else 'KOSDAQ',
             's': KR_SECTOR_OVERRIDE.get(r.Code) or NAVER_INV.get(nav.get(r.Code)) or kr_sector(r.Industry),
             'ind': nav.get(r.Code) or (r.Industry if isinstance(r.Industry, str) else ''),
             'mc': int(v) // 100_000_000 if (v := mc.get(r.Code)) and v == v else 0} for r in d.itertuples()]  # 시가총액(억원)
    etc = sum(x['s'] == '기타' for x in out)
    log(f'국내 섹터: 네이버 업종 {len(nav)}개 코드, 기타 {etc}/{len(out)}')
    if out and etc > len(out) * 0.3:
        log('⚠ 국내 섹터 분류 실패 의심(기타 30% 초과) — 업종 자료원 확인 필요')
    return out


def sp500_prev():
    """S&P500 목록 대체: 배포된 직전 universe.json 의 S&P500 항목(위키백과가 자동 요청을 막을 때, 11/30 429)."""
    req = urllib.request.Request(SITE_URL + 'data/universe.json', headers={'User-Agent': 'Mozilla/5.0'})
    d = json.loads(urllib.request.urlopen(req, timeout=60).read())
    return [{'id': x['id'], 'n': x['n'], 'm': 'S&P500', 's': x['s'], 'ind': x.get('ind', '')}
            for x in d['items'] if x.get('m') == 'S&P500']


def us_universe():
    fix = {'BRKB': 'BRK.B', 'BFB': 'BF.B'}  # FDR 목록은 점(.)이 빠진 표기
    items = None
    for i in range(3):
        try:
            u = fdr.StockListing('S&P500')
            items = [{'id': f"US:{fix.get(r.Symbol, r.Symbol)}", 'n': r.Name, 'm': 'S&P500',
                      's': US_SECTOR_KO.get(r.Sector, r.Sector), 'ind': r.Industry} for r in u.itertuples()]
            break
        except Exception as e:
            log(f'S&P500 목록 실패 {i + 1}/3', e)
            time.sleep(20 * (i + 1))
    if not items:
        items = sp500_prev()
        log(f'S&P500 목록 = 배포된 직전 목록 {len(items)}개로 대체')
    have = {it['id'] for it in items}
    try:
        nq = fdr.StockListing('NASDAQ')
        for r in nq.itertuples():
            sym, ind = str(r.Symbol), r.Industry if isinstance(r.Industry, str) else ''
            if f'US:{sym}' in have or ind in NQ_EXCLUDE or not ind or not re.fullmatch(r'[A-Z]{1,5}', sym):
                continue
            sec = next((n for n, kws in NQ_RULES if any(k in ind for k in kws)), '기타')
            items.append({'id': f'US:{sym}', 'n': r.Name, 'm': 'NASDAQ', 's': sec, 'ind': ind, 'nq': 1})
    except Exception as e:
        log('나스닥 목록 실패', e)
    items += [{'id': f"US:{k}", 'n': v, 'm': 'ETF', 's': 'ETF'} for k, v in US_ETF.items()]
    return items


# ---------- 섹터 고정표 (사용자 승인 없이 섹터 분류가 바뀌지 않게) ----------
# 저장소의 sectors_lock.json = 승인된 종목 → 섹터. 빌드는 항상 이것을 우선(외부 업종 자료원이 깨지거나 바뀌어도 그대로),
# 고정표에 없는 새 종목만 그날 분류를 씀. 고정표 갱신은 사용자 승인 후 로컬에서 --update-sector-lock 으로만(빌드 서버는 고치지 않음).
SECTOR_LOCK = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'sectors_lock.json')
SECTOR_CHECK = {}


def apply_rules(uni, mk, lock):
    """재분류 규칙(고정표의 'rules' → 시장별 목록, 위에서부터 차례로) — 종목을 하나씩 고치지 않고 섹터를 나누기·합치기·이름 바꾸기.
    {"from": "정보기술", "to": "IT"}            = 섹터 이름 바꾸기·합치기
    {"ind": "Semiconductors", "to": "반도체"}    = 업종(ind)에 이 글자가 든 종목을 다른 섹터로 분리(선택 "from": 원래 섹터 한정)
    {"id": "US:NVDA", "to": "반도체"}            = 개별 종목 보정
    규칙 변경도 사용자 승인 후에만 커밋."""
    for r in lock.get('rules', {}).get(mk, []):
        for x in uni:
            if 'from' in r and x['s'] != r['from']:
                continue
            if 'ind' in r and r['ind'] not in (x.get('ind') or ''):
                continue
            if 'id' in r and x['id'] != r['id']:
                continue
            x['s'] = r['to']


def lock_sectors(uni, mk, update=False, diff_only=False):
    lock = json.load(open(SECTOR_LOCK, encoding='utf-8')) if os.path.exists(SECTOR_LOCK) else {}
    if diff_only:                                            # 승인 판단용: 자료원(+규칙) 분류가 고정표와 어떻게 다른지 미리 보기
        live = {x['id']: x['s'] for x in uni}
        L = lock.get(mk, {})
        moves = defaultdict(list)
        for x in uni:
            if x['id'] in L and L[x['id']] != x['s']:
                moves[(L[x['id']], x['s'])].append(x['n'])
        log(f'[섹터 미리 보기 {mk}] 고정표 {len(L)} · 자료원 {len(live)} · 새 종목 {sum(i not in L for i in live)} · 옮겨질 종목 {sum(len(v) for v in moves.values())}')
        for (a_, b_), names in sorted(moves.items(), key=lambda kv: -len(kv[1])):
            log(f'  {a_} → {b_}: {len(names)}종목 (예: {", ".join(names[:5])})')
        return
    if update:
        lock[mk] = {x['id']: x['s'] for x in uni}
        lock['updated'] = dt.date.today().isoformat()
        with open(SECTOR_LOCK, 'w', encoding='utf-8') as f:
            json.dump(lock, f, ensure_ascii=False, indent=0, sort_keys=True)
        log(f'섹터 고정표 갱신({mk}) {len(lock[mk])}종목 — 커밋 전 사용자 승인 필요')
        return
    L = lock.get(mk, {})
    diff, new, etc = [], 0, sum(x['s'] == '기타' for x in uni)
    for x in uni:
        s = L.get(x['id'])
        if s is None:
            new += 1
        elif s != x['s']:
            diff.append((x['id'], x['s'], s))
            x['s'] = s                                        # 승인된 섹터 유지
    SECTOR_CHECK[mk] = {'locked': len(L), 'new': new, 'changed_by_source': len(diff),
                        'source_etc': etc, 'total': len(uni), 'sample': diff[:20]}
    log(f'섹터 고정({mk}): 고정표 {len(L)} · 새 종목 {new} · 자료원과 다름 {len(diff)}(고정표 유지) · 자료원 기타 {etc}/{len(uni)}')
    if not L:
        log(f'⚠ 섹터 고정표({mk}) 없음 — 자료원 분류 그대로 사용')
    elif len(diff) > len(uni) * 0.05 or etc > len(uni) * 0.3:
        log(f'⚠ 섹터 자료원 이상 의심({mk}) — 고정표로 유지함, 확인 후 사용자 승인 받아 갱신')
    apply_rules(uni, mk, lock)                               # 승인된 재분류 규칙(나누기·합치기·이름 바꾸기)


# ---------- 오닐 묶음 시계열 기록 (저장소에 커밋하지 않고, 배포된 직전 파일을 받아 오늘을 덧붙임) ----------
SITE_URL = os.environ.get('SITE_URL', 'https://sbhong2008.github.io/chart-3axis/')
HIST_BACK, HIST_KEEP = 40, 120                               # 기록 없을 때 다시 계산할 영업일 · 보관 영업일


def load_hist():
    try:
        req = urllib.request.Request(SITE_URL + 'data/oneil_hist.json', headers={'User-Agent': 'Mozilla/5.0'})
        h = json.load(urllib.request.urlopen(req, timeout=30))
        log('오닐 묶음 기록 불러옴', {k: len(v) for k, v in h.get('g', {}).items()})
    except Exception as e:
        log('오닐 묶음 기록 없음 → 새로 만듦', e)
        h = {}
    h.setdefault('g', {}); h.setdefault('w', {})
    if h.get('v') != oneil.RULE_V:                           # 묶음 규칙이 바뀜 → 옛 묶음 기록은 버리고 다시 계산(파동 기록 w 는 그대로)
        log(f'오닐 묶음 규칙 v{h.get("v", 1)} → v{oneil.RULE_V}: 묶음 기록 다시 계산')
        h['g'], h['v'] = {}, oneil.RULE_V
    return h


def save_hist(out, h):
    with open(os.path.join(out, 'data', 'oneil_hist.json'), 'w', encoding='utf-8') as f:
        json.dump(h, f, separators=(',', ':'), ensure_ascii=False)


def cp_hist(out, today, bars, kept):
    """차트 패턴 × 엘리엇 비교 기록(data/cp_hist.json, 커밋 안 함 — 배포된 직전 파일에 오늘을 덧붙임, 250일 보관) → 시장별 비교 구분 성과.
    과거 엘리엇 해석은 오늘 다시 센 것(미래를 봄)이라, 비교 효과는 그날 기록만으로 앞으로 쌓아 검증."""
    try:
        req = urllib.request.Request(SITE_URL + 'data/cp_hist.json', headers={'User-Agent': 'Mozilla/5.0'})
        H = json.load(urllib.request.urlopen(req, timeout=30))
    except Exception as e:
        log('차트 패턴 기록 없음 → 새로 만듦', e)
        H = {}
    for mk, ix in (('KR', 'IX:KS11'), ('US', 'IX:GSPC')):
        days = [x['time'] for x in bars.get(ix, [])]
        rows = [x for x in today if x[0].startswith(mk + ':')]
        if days and rows:
            H[days[-1]] = [x for x in H.get(days[-1], []) if not x[0].startswith(mk + ':')] + rows
        for d in [d for d in H if days and d < days[-250:][0]]:   # 보관 기간보다 옛 날짜(지수 자료가 잘린 날의 잘못된 기록) 제거
            del H[d]
    for d in sorted(H)[:-250]:
        del H[d]
    with open(os.path.join(out, 'data', 'cp_hist.json'), 'w', encoding='utf-8') as f:
        json.dump(H, f, separators=(',', ':'), ensure_ascii=False)
    closes = {it['id']: [x['close'] for x in bars[it['id']]] for it in kept if it['id'] in bars and it['id'][:3] in ('KR:', 'US:')}
    tix = {i: {x['time']: k for k, x in enumerate(bars[i])} for i in closes}
    return {mk: cpat.hist_stats({d: [x for x in r if x[0].startswith(mk + ':')] for d, r in H.items()}, closes, tix) for mk in ('KR', 'US')}


# ---------- 시세 ----------
EW = {}      # id → 엘리엇 다층 파동(elliott.analyze)
EW_FAIL = set()  # 엘리엇 계산 예외가 난 종목 → 직전 배포 산출물의 파동을 유지(사용자 12/12, 065680 2026-02-02 KeyError 같은 경우 빌드는 계속)
EWS = {}     # id → 주봉 등급 상태(elliott.state_dump) — 화면 '파동 옮기기' 미리보기(브라우저 Pyodide 가 일봉 부분만 다시 셈), data/w/<f>.json
EWL = {}     # id → (장기 일봉 또는 None, 화면 시작일): 파동 시점 1년치 다시 세기(지수·섹터지수·대장주)
EWH = {}     # id → [(날짜, 그날까지 자료로 센 등급별 파동)] — 화면 '파동 시점' 슬라이더
EWH_SPAN, EWH_STEP = 250, 5   # 다시 세기: 최근 250거래일을 5거래일 간격으로
EWH_KEEP = 250                # 매일 쌓는 기록(전 종목) 보관 거래일
EWH_LEAD = 1                  # 섹터별 대장주 수(국내 시가총액·미국 20일 거래대금 상위) — 1년치 다시 세기 대상
ITEM = {}                     # id → 종목 항목(대장주 고르기용)
LEAD = defaultdict(list)      # (시장, 섹터) → [(점수, id)] 상위 EWH_LEAD
import hashlib, threading
_LK = threading.Lock()
# 사용자 파동 고정점(12/1): 저장소 ew_pins.json = {종목 id: [[등급, 날짜, 표기, 고점끝 1/저점끝 0, 만든 날(12/20)], ...]} — 화면 '파동 옮기기'가 커밋,
# 그 날짜를 그 등급 파동 끝으로 강제하고 뒤는 같은 규칙으로 다시 셈(elliott.analyze pins). 지수·종목만(섹터지수 id 는 빌드마다 바뀜)
PINS_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'ew_pins.json')
try:
    PINS = {k: v for k, v in json.load(open(PINS_PATH, encoding='utf-8')).items() if v and not k.startswith('SEC:')}
except Exception:
    PINS = {}
# 파동 규칙 버전 = elliott.py 내용 + 기록 방식. 바뀌면 쌓인 기록은 옛 규칙이라 버림(항상 최신 규칙으로만 보여 줌)
EW_VER = hashlib.sha1((open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'elliott.py'), 'rb').read()
                       + f'{EWH_SPAN}/{EWH_STEP}/730'.encode())).hexdigest()[:12]


def ew_trim(lv, start):
    """기록용: 화면 시작일 이후 끝났거나 진행 중인 행만(진행 중 행 끝 = 그날 → 0, 같은 해석이 이어진 날을 묶기 위해)"""
    return [[g, [[0, *r[1:]] if r[2] else r for r in rows if r[0] >= start or r[2]]] for g, rows in lv]


def ewh_one(args):
    """파동 시점 다시 세기: 최근 EWH_SPAN 거래일을 EWH_STEP 간격으로 그날까지 자료만으로 다시 셈(오늘 제외).
    본 계산과 똑같이 부름 — 장기 일봉 있으면 analyze(그날 기준 2년, 그날까지 장기), 없으면(섹터지수) analyze(그날까지 화면 자료)"""
    k, b, d, start = args[:4]
    extra = args[4] if len(args) > 4 else ()                 # 규칙 버전이 바뀐 날: 옛 기록 날짜도 새 규칙으로 다시 셈(복원)
    only = args[5] if len(args) > 5 else False               # True = 그 날짜들만(대장주 아닌 종목 복원)
    out = []
    src = b or d
    if not src:
        return k, []                                         # 자료 없음(받기 실패)
    n = len(src)
    ix = {x['time']: i for i, x in enumerate(src)}
    cuts = set() if only else set(range(max(1, n - EWH_SPAN), n - 1, EWH_STEP))
    cuts |= {ix[t] for t in extra if t in ix and 0 < ix[t] < n - 1}
    for cut in sorted(cuts):
        bb = src[:cut + 1]
        try:
            if b:
                d0 = (dt.date.fromisoformat(bb[-1]['time']) - dt.timedelta(days=730)).isoformat()
                # 그날 이전에 '만든' 고정점만(5번째 = 만든 날, 12/20 — 파동 끝 날짜 기준이면 나중에 찍은 고정점이 과거 시점에 섞임)
                pz = [x for x in PINS.get(k, []) if x[1] < bb[-1]['time'] and len(x) > 4 and x[4] <= bb[-1]['time']] or None
                ew = elliott.analyze([x for x in bb if x['time'] >= d0], bb, pins=pz)
            else:
                ew = elliott.analyze(bb)
        except Exception:
            continue
        out.append((bb[-1]['time'], ew_trim(ew['lv'], start)))
    return k, out


EH_J = None   # 배포된 직전 파동 기록 묶음(미리 받음)
EH_RESTORE = False   # 규칙 버전이 바뀐 날 옛 기록 날짜를 새 규칙으로 다시 세어 복원 — 엔진 v2(12/13)는 종목당 계산이 5~10배라 이번엔 끔(옛 기록 버림)
EH_OLD = {}   # 규칙 버전이 바뀌었을 때: id → 옛 기록 날짜들(새 규칙으로 같은 날짜를 다시 세어 기록 복원, 사용자 12/12)
RFUT = {}     # id → 복원 계산 Future(대장주 아닌 종목, 장기 일봉을 받은 자리에서 바로 별도 프로세스로)
_RP = None
_RLK = threading.Lock()   # 복원 제출 잠금(lead_note 가 _LK 를 잡은 채 부르므로 따로)


def eh_prefetch():
    """직전 파동 기록 묶음을 자료 받기 전에 받아 둠 — 규칙 버전이 다르면 날짜만 남겨 복원 대상으로"""
    global EH_J, EH_OLD
    import gzip
    j = {}
    for t in range(4):
        try:
            req = urllib.request.Request(SITE_URL + 'data/eh_all.json.gz', headers={'User-Agent': 'Mozilla/5.0'})
            j = json.loads(gzip.decompress(urllib.request.urlopen(req, timeout=120).read()))
            break
        except urllib.error.HTTPError as e:
            if e.code == 404:
                log('파동 기록 묶음 없음 → 새로 쌓음'); break
        except Exception as e:
            log('파동 기록 받기 실패', t + 1, e)
        time.sleep(3 + 5 * t)
    EH_J = j
    if j and j.get('v') != EW_VER and not EH_RESTORE:
        log(f'파동 규칙이 바뀜 {j.get("v")} → {EW_VER}: 옛 기록은 버리고 새로 쌓음(엔진 v2, 복원 끔)')
    elif j and j.get('v') != EW_VER:
        EH_OLD = {k: sorted({d for ds, _ in (v.get('h') or []) for d in ds}) for k, v in (j.get('d') or {}).items()}
        log(f'파동 규칙이 바뀜 {j.get("v")} → {EW_VER}: 옛 기록 {len(EH_OLD)}종목 · {sum(map(len, EH_OLD.values()))}시점을 새 규칙으로 다시 세어 복원')


def restore_submit(k, b, start):
    """대장주 아닌 종목의 옛 기록 날짜를 새 규칙으로 다시 셈(별도 프로세스, 결과는 main 에서 모음)"""
    global _RP
    if k not in EH_OLD or k in RFUT or not b or k.startswith('SEC:'):
        return
    with _RLK:
        if _RP is None:
            import multiprocessing as mp
            from concurrent.futures import ProcessPoolExecutor
            _RP = ProcessPoolExecutor(max(2, os.cpu_count() or 2), mp_context=mp.get_context('spawn'), initializer=_die_with_parent)
        RFUT[k] = _RP.submit(ewh_one, (k, b, None, start, EH_OLD[k], True))


def eh_path(it):
    mk, code = it['id'].split(':')
    return mk + '/' + re.sub(r'[^A-Za-z0-9.\-]', '_', code)


def load_eh(ids):
    """배포된 직전 파동 기록 묶음(data/eh_all.json.gz, 전 종목 한 파일)을 받아 옴 — 규칙 버전이 다르면 버림"""
    if EH_J is None:
        eh_prefetch()
    j = EH_J or {}
    if j and j.get('v') != EW_VER:
        j = {}                                               # 옛 규칙 기록 = 버리고 복원분(EWH)으로 채움
    D = j.get('d') or {}
    res = {k: eh_decode(D[k]) for k in ids if k in D}
    log(f'파동 기록 불러옴 {len(res)}/{len(ids)}')
    return res


def eh_encode(groups):
    """[[날짜들, lv]] → 행 표 하나(같은 행은 한 번만) + 묶음마다 등급별 행 번호를 연속 구간 [시작, 개수, …]으로:
    {'r': [행들], 'h': [[날짜들, [[등급, [시작, 개수, …]]]]]}"""
    tab, ix, out = [], {}, []
    for ds, lv in groups:
        D = []
        for g, rows in lv:
            runs = []
            for r in rows:
                k = json.dumps(r, separators=(',', ':'), ensure_ascii=False)
                if k not in ix:
                    ix[k] = len(tab); tab.append(r)
                n = ix[k]
                if runs and runs[-2] + runs[-1] == n:
                    runs[-1] += 1
                else:
                    runs += [n, 1]
            D.append([g, runs])
        out.append([ds, D])
    return {'r': tab, 'h': out}


def eh_decode(j):
    tab = j.get('r') or []
    return [[ds, [[g, [tab[a + t] for a, c in zip(runs[::2], runs[1::2]) for t in range(c)]] for g, runs in D]]
            for ds, D in j.get('h') or []]


def eh_merge(prev, fresh):
    """prev = [[날짜들, lv]] (직전 기록), fresh = [(날짜, lv)] (이번 빌드 계산, 우선) → 날짜순 묶음, 최근 EWH_KEEP 일"""
    by = {}
    for ds, lv in prev:
        for d in ds:
            by[d] = lv
    for d, lv in fresh:
        by[d] = lv
    out = []
    for d in sorted(by)[-EWH_KEEP:]:
        if out and out[-1][1] == by[d]:
            out[-1][0].append(d)
        else:
            out.append([[d], by[d]])
    return out


def lead_note(k, b):
    """대장주 후보면 장기 일봉을 남김(섹터별 상위 EWH_LEAD, 국내 = 시가총액, 미국 = 20일 평균 거래대금)"""
    it = ITEM.get(k)
    if not it or it.get('m') == 'ETF' or k[:2] not in ('KR', 'US'):
        return False
    sc = it.get('mc') or 0 if k[:2] == 'KR' else sum(x['close'] * x['volume'] for x in b[-20:]) / 20
    key = (k[:2], it.get('s'))
    with _LK:
        L = LEAD[key]
        if len(L) >= EWH_LEAD and sc <= L[-1][0]:
            return False
        L.append((sc, k)); L.sort(reverse=True)
        for _, x in L[EWH_LEAD:]:
            e_ = EWL.pop(x, None)
            if e_ and x in EH_OLD:
                restore_submit(x, e_[0], e_[2])
        del L[EWH_LEAD:]
        return True


LSTART = None  # 장기(주봉 등급용) 시작일 — main 에서 설정


def keep(k, b, start):
    """장기 일봉 b 로 엘리엇(일봉 2년 + 주봉 10년 등급)을 계산하고, 화면용 기간(start~)만 돌려줌."""
    d = [x for x in b if x['time'] >= start]
    if b and (k.startswith('IX:') or lead_note(k, b)):
        EWL[k] = (b, None, start)
    elif k in EH_OLD:
        restore_submit(k, b, start)
    if b:
        EWFUT[k] = _ew_pool().submit(ew_job, (k, b, d, PINS.get(k)))   # 엘리엇 본 계산 = 별도 프로세스(엔진 v2 종목당 약 0.5~1초)
    return d


EWFUT = {}    # id → 엘리엇 본 계산 Future
_EWP = None


def _ew_pool():
    global _EWP
    with _RLK:
        if _EWP is None:
            import multiprocessing as mp
            from concurrent.futures import ProcessPoolExecutor
            _EWP = ProcessPoolExecutor(max(2, os.cpu_count() or 2), mp_context=mp.get_context('spawn'), initializer=_die_with_parent)
        return _EWP


def ew_job(args):
    """엘리엇 본 계산(별도 프로세스): 장기 일봉 b → 주봉 상태, 화면 일봉 d → 파동"""
    k, b, d, pins = args
    try:
        ws = elliott.weekly_state(b)
        return k, elliott.analyze_rest(d, ws, pins=pins), (None if k.startswith('SEC:') else elliott.state_dump(ws)), None
    except Exception as e:
        return k, None, None, repr(e)


def ew_collect():
    """본 계산 결과 모음 — 예외 종목은 EW_FAIL(직전 배포 파동 유지)"""
    t0, nf = time.time(), 0
    for k, f_ in EWFUT.items():
        try:
            _, ew, st, err = f_.result()
        except Exception as e:
            ew, st, err = None, None, repr(e)
        if ew is None:
            log('엘리엇 실패', k, err)
            EW_FAIL.add(k); nf += 1
            continue
        EW[k] = ew
        if st is not None:
            EWS[k] = st
    if _EWP is not None:
        _EWP.shutdown()
    log(f'엘리엇 본 계산 {len(EWFUT)}종목 (실패 {nf}) 대기 {time.time() - t0:.0f}초')


def nodiv(lv, b):
    """엔진 출력 dup=1(하위로 안 나뉜) 구간마다 [등급, 시작, 끝, 다리 수, 1=진행/0=완료, 라벨] — 화면 '하위 미분할' 사유 표시.
    완료 = 그 구간 일봉 종가 지그재그 1% 문턱 다리 수(엔진 FINE_SUB 의 가장 촘촘한 문턱), 진행 = 다시 세기 단위 다리(일봉 문턱 × UNIT_K, 종가) 수"""
    if not b:
        return []
    T = [x['time'] for x in b]
    C = [x['close'] for x in b]
    ix = {t: i for i, t in enumerate(T)}
    zz = None
    out = []
    for g, rows in lv:
        for r in rows:
            if len(r) < 6 or r[5] != 1 or r[3] not in ix or r[0] not in ix:
                continue
            s_, e_ = ix[r[3]], ix[r[0]]
            if e_ <= s_:
                continue
            if r[2]:
                if zz is None:
                    th = elliott.auto_th([x['high'] for x in b], [x['low'] for x in b], C, 1.5, .02, .08)
                    zz = [p_[0] for p_ in elliott.zigzag(C, C, th * elliott.UNIT_K)]
                n_ = 1 + sum(1 for q in zz if s_ < q < e_)
            else:
                fu = elliott._fine_units(C, s_, e_, bool(r[4]), .01)
                n_ = len(fu) if fu else 1
            out.append([g, r[3], r[0], n_, 1 if r[2] else 0, r[1]])
    return out


def ew_fallback(items):
    """엘리엇 예외 종목 = 직전 배포 산출물의 파동(ew)·주봉 상태 유지 + 경고(사용자 12/12 — 빌드는 멈추지 않음)"""
    for it in items:
        k = it['id']
        if k in EW_FAIL and k not in EW:
            try:
                pj = json.loads(urllib.request.urlopen(f"{SITE_URL}data/p/{eh_path(it)}.json", timeout=30).read())
                if pj.get('ew'):
                    EW[k] = pj['ew']
                    log('경고: 엘리엇 실패 → 직전 배포 파동 유지', k)
                else:
                    log('경고: 엘리엇 실패 → 직전 배포에도 파동 없음', k)
                try:
                    wj = json.loads(urllib.request.urlopen(f"{SITE_URL}data/w/{eh_path(it)}.json", timeout=30).read())
                    wj.pop('x', None)
                    EWS[k] = wj
                except Exception:
                    pass
            except Exception as e:
                log('경고: 엘리엇 실패 → 직전 파동 받기 실패', k, e)


def ix_hole(b, start):
    """국내 지수 일봉이 온전한지: FDR 은 연도별 파일을 받다 실패한 해를 알림 없이 빼고 돌려줌(2026-12-25 코스피 누락·코스닥 1년 전까지만 배포됨).
    빠진 데가 있으면 이유, 없으면 None. 정상 최대 공백 = 11일(2000~)."""
    if not b:
        return '빈 자료'
    ds = [dt.date.fromisoformat(x['time']) for x in b]
    ds = [dt.date.fromisoformat(start)] + ds + [dt.date.today()]
    g, d = max((y - x, x) for x, y in zip(ds, ds[1:]))
    return f'{d} 뒤 {g.days}일 빔' if g.days > 15 else None


NAVER_DAYS = 3000   # 네이버 일봉 한 번 요청 일수(2026-12-31 부터 5,000일↑ 요청은 403 거부, FDR 은 6,000일로 고정이라 국내 전 종목 실패)


def kr_bars(code, start):
    """국내 종목 일봉: FDR 과 같은 네이버 자료(수정주가)를 거부되지 않는 일수로 직접 받음. 거부·오류는 예외(재시도), 자료 없음은 빈 목록."""
    url = f'https://fchart.stock.naver.com/sise.nhn?timeframe=day&count={NAVER_DAYS}&requestType=0&symbol={code}'
    with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'}), timeout=30) as r:
        txt = r.read().decode('euc-kr', 'replace')
    if '<chartdata' not in txt:
        raise ValueError('네이버 일봉 응답 형식이 다름')
    rows = [x.split('|') for x in re.findall(r'<item data="(.*?)" />', txt)]
    if not rows:
        return []
    df = pd.DataFrame([[float(v) if v else math.nan for v in x[1:6]] for x in rows], columns=['Open', 'High', 'Low', 'Close', 'Volume'],
                      index=pd.to_datetime([x[0] for x in rows], format='%Y%m%d')).sort_index()
    return to_bars(df.loc[start:])


def fetch_fdr(pairs, start, label):
    """pairs: [(id, fdr심볼)]"""
    res = {}

    def one(p):
        err, ix = None, p[0].startswith('IX:')
        for k in range(6 if ix else 3):
            try:
                b = to_bars(fdr.DataReader(p[1], LSTART or start)) if ix else kr_bars(p[1], LSTART or start)
                if ix and (why := ix_hole(b, LSTART or start)):
                    raise ValueError(why)
                return p[0], b
            except Exception as e:
                err = e; time.sleep(10 * (k + 1) if ix else 1 + k * 2)
        log(label, '실패', p[1], err)
        if ix:
            sys.exit(f'{label} {p[1]} 자료가 온전하지 않음({err}) — 배포 중단(사이트는 직전 배포 유지)')
        return p[0], []

    with ThreadPoolExecutor(8) as ex:
        for n, f in enumerate(as_completed([ex.submit(one, p) for p in pairs]), 1):
            k, b = f.result(); res[k] = keep(k, b, start)
            if n == 100 and not any(res.values()):           # 자료원이 통째로 막힘 → 끝까지 기다리지 않고 바로 중단
                ex.shutdown(wait=False, cancel_futures=True)
                sys.exit(f'{label} 처음 100종목을 하나도 못 받음 — 배포 중단(사이트는 직전 배포 유지)')
            if n % 500 == 0:
                log(f'{label} {n}/{len(pairs)}')
    return res


def us_last_day(tries=4, wait=120):
    """미국 마지막 정규장 마감일(SPY 시세 시각 기준 — 휴장일도 맞음). 야후 일봉에 그날 종가가 아직 없으면 기다렸다 다시 확인."""
    day = None
    for k in range(tries):
        try:
            t = yf.Ticker('SPY')
            h = t.history(period='5d')
            m = t.history_metadata
            tm, end = m['regularMarketTime'], m['currentTradingPeriod']['regular']['end']
            d = dt.datetime.fromtimestamp(tm, ZoneInfo('America/New_York')).date()
            if time.time() < end and d == dt.datetime.fromtimestamp(end, ZoneInfo('America/New_York')).date():
                return None                                  # 장중 — 마감 종가가 아직 없음
            day = d.isoformat()
            have = h['Close'].dropna().index[-1].strftime('%Y-%m-%d')
            if have >= day:
                return day
            log(f'미국 {day} 종가가 야후 일봉에 아직 없음(마지막 {have}) {k + 1}/{tries}')
        except Exception as e:
            log('미국 마지막 거래일 확인 실패', e)
        if k < tries - 1:
            time.sleep(wait)
    return day


def fetch_yf(pairs, start, label, chunk=100, last=None):
    """pairs: [(id, 야후심볼)], last = 있어야 할 마지막 거래일(모자란 종목은 한 번 더 받음)"""
    res, stale, got = {}, 0, 0

    def again(old):
        """마지막 거래일 봉이 빠진 종목만 다시 받음 → {심볼: 일봉}"""
        try:
            d2 = yf.download(old, start=LSTART or start, group_by='ticker', auto_adjust=True, threads=True, progress=False)
            return {s: to_bars(d2[s].dropna(how='all')) for s in old}
        except Exception as e:
            log(label, '다시 받기 실패', e); return {}

    for k in range(0, len(pairs), chunk):
        part = pairs[k:k + chunk]
        syms = [s for _, s in part]
        try:
            df = yf.download(syms, start=LSTART or start, group_by='ticker', auto_adjust=True, threads=True, progress=False)
        except Exception as e:
            log(label, '묶음 실패', e); continue
        raw = {}
        for _, s in part:
            try:
                raw[s] = to_bars(df[s].dropna(how='all')) if len(syms) > 1 else to_bars(df.dropna(how='all'))
            except Exception:
                raw[s] = []
        if last:
            old = [s for s in syms if raw[s] and raw[s][-1]['time'] < last]
            for s, b in (again(old) if old else {}).items():
                if b and b[-1]['time'] > raw[s][-1]['time']:
                    raw[s] = b
            got += sum(1 for s in syms if raw[s])
            stale += sum(1 for s in syms if raw[s] and raw[s][-1]['time'] < last)
        for i, s in part:
            try:
                res[i] = keep(i, raw[s], start)
            except Exception:
                res[i] = []
        log(f'{label} {min(k + chunk, len(pairs))}/{len(pairs)}')
    if last:
        log(f'{label} 마지막 거래일 {last}: 그날 종가 없는 종목 {stale}/{got}')
        if stale > got * .2:
            print(f'::warning::{label} {last} 종가가 빠진 종목 {stale}/{got} — 화면 종가가 하루 이상 늦음', flush=True)
    return res


SHORT_DAYS = 130  # 공매도 비중 수집 기간(거래일, 약 6개월)


def short_days(n):
    d, out = dt.date.today(), []
    while len(out) < n + 15:          # 휴일 여유
        if d.weekday() < 5:
            out.append(d)
        d -= dt.timedelta(days=1)
    return out


def fetch_finra_short(symbols):
    """미국: FINRA Reg SHO 일별 공매도 거래량(CNMS) → {심볼: {날짜: 비중%}}. 심볼 BRK.B → BRK/B."""
    want = {s.replace('.', '/'): s for s in symbols}
    res = defaultdict(dict)

    def one(d):
        url = f'https://cdn.finra.org/equity/regsho/daily/CNMSshvol{d:%Y%m%d}.txt'
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'}), timeout=30) as r:
                return d, r.read().decode()
        except Exception:
            return d, ''                 # 휴일·미게시

    with ThreadPoolExecutor(8) as ex:
        ok = 0
        for d, txt in ex.map(one, short_days(SHORT_DAYS)):
            if not txt:
                continue
            ok += 1
            day = d.isoformat()
            for ln in txt.splitlines()[1:]:
                p = ln.split('|')
                if len(p) >= 5 and p[1] in want:
                    try:
                        tot = float(p[4])
                        if tot > 0:
                            res[want[p[1]]][day] = round(float(p[2]) / tot * 100, 1)
                    except ValueError:
                        pass
    log('공매도(FINRA)', ok, '일 ·', len(res), '종목')
    return res


def fetch_krx_short(codes):
    """국내: KRX 공매도 거래량 비중(pykrx, KRX 로그인 필요). 자격 없으면 빈 결과."""
    if not (os.environ.get('KRX_ID') and os.environ.get('KRX_PW')):
        log('공매도(KRX) 건너뜀: KRX_ID·KRX_PW 없음')
        return {}
    try:
        from pykrx import stock
    except Exception as e:
        log('공매도(KRX) 건너뜀: pykrx 없음', e); return {}
    want, res, ok = set(codes), defaultdict(dict), 0
    t0, fails = time.time(), 0

    def get(ds, mkt):
        # KRX 가 연속 요청을 거부하면 pykrx 가 빈 표를 돌려줌 → 쉬었다가 최대 3번 시도(휴장일도 빈 표라 몇 초 낭비는 감수)
        nonlocal fails
        for k in range(3):
            try:
                df = stock.get_shorting_volume_by_ticker(ds, mkt)
                if df is not None and not df.empty and '비중' in df.columns:
                    fails = 0
                    return df
            except Exception:
                pass
            fails += 1
            time.sleep(20 if fails >= 5 else 2 * (k + 1))
        return None

    for d in short_days(SHORT_DAYS):
        if time.time() - t0 > 900:           # 최대 15분: 넘으면 받은 만큼만 사용
            log('공매도(KRX) 시간 제한으로 중단'); break
        got = False
        for mkt in ('KOSPI', 'KOSDAQ'):
            df = get(d.strftime('%Y%m%d'), mkt)
            time.sleep(.4)                   # 요청 간격
            if df is None:
                continue
            got = True
            for code, v in df['비중'].items():
                if code in want and v == v:
                    res[code][d.isoformat()] = round(float(v), 1)
        ok += got
    log('공매도(KRX)', ok, '일 ·', len(res), '종목')
    return res


def sector_index(member_bars):
    """동일가중 섹터지수: 종목별 일간 변화율(시·고·저·종 / 전일 종가)의 평균을 누적. 거래량 = 거래대금 합."""
    by = {}
    for bars in member_bars:
        for p, b in zip(bars, bars[1:]):
            pc = p['close']
            if abs(b['close'] / pc - 1) > .5:  # 액면분할·데이터 오류 제외
                continue
            e = by.setdefault(b['time'], [0, 0, 0, 0, 0, 0])
            e[0] += b['open'] / pc; e[1] += b['high'] / pc; e[2] += b['low'] / pc; e[3] += b['close'] / pc
            e[4] += b['close'] * b['volume']; e[5] += 1
    out, lv = [], 1000.0
    for t in sorted(by):
        o, h, l, c, val, n = by[t]
        b = {'time': t, 'open': lv * o / n, 'high': lv * h / n, 'low': lv * l / n, 'close': lv * c / n, 'volume': val}
        b['high'] = max(b['high'], b['open'], b['close']); b['low'] = min(b['low'], b['open'], b['close'])
        out.append(b); lv = b['close']
    return out


def write_bars(path, bars, digits, ew=None, extra=None):
    r = (lambda x: round(x, digits)) if digits else (lambda x: int(round(x)))
    obj = {'t': [b['time'] for b in bars], 'o': [r(b['open']) for b in bars], 'h': [r(b['high']) for b in bars],
           'l': [r(b['low']) for b in bars], 'c': [r(b['close']) for b in bars], 'v': [int(b['volume']) for b in bars]}
    if any('sr' in b for b in bars):
        obj['sr'] = [b.get('sr') for b in bars]
    if ew:
        obj['ew'] = ew
    for k, v in (extra or {}).items():
        if v:
            obj[k] = v                                       # 오닐: pat(바닥 패턴)·os(신호)·ms(시장 상태 사건)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w') as f:
        json.dump(obj, f, separators=(',', ':'), ensure_ascii=False)


def agg(samples):
    """일일 검증 집계. 표본 [(구분,키,최근,f5,f20,날짜)] →
    {구분: {키: {all, rec, h1, h2, v}}}  v = 판정(유효/약함/역효과/보류):
    기간을 앞·뒤 절반으로 나눠 둘 다 기준 대비 20일 초과수익 +0.5%p 이상·적중률 +2%p 이상(표본 100 이상)이면 '유효',
    둘 다 반대 방향이면 '역효과', 그 외 '약함'. 매일 다시 계산 → 신호 표시(색)가 자동 조정됨."""
    if not samples:
        return {}
    dates = sorted({x[5] for x in samples})
    cut = dates[len(dates) // 2]
    acc = defaultdict(lambda: {'all': [], 'rec': [], 'h1': [], 'h2': []})
    for kind, key, rec, f5, f20, t in samples:
        d = acc[(kind, key)]
        d['all'].append((f5, f20)); d['h1' if t < cut else 'h2'].append((f5, f20))
        if rec:
            d['rec'].append((f5, f20))

    def st(v, key):
        if not v:
            return None
        n = len(v)
        bear = key in BEAR or key in cpat.BEAR or key == '약세'
        hit = lambda i: sum(1 for x in v if (x[i] < 0 if bear else x[i] > 0)) / n * 100
        return {'n': n, 'f5': round(sum(x[0] for x in v) / n * 100, 2), 'f20': round(sum(x[1] for x in v) / n * 100, 2),
                'h5': round(hit(0), 1), 'h20': round(hit(1), 1)}
    out = defaultdict(dict)
    for (kind, key), d in acc.items():
        out[kind][key] = {k: st(d[k], key) for k in ('all', 'rec', 'h1', 'h2')}
    base = out.get('rg', {}).get('전체(기준)')
    for kind in out:
        for key, x in out[kind].items():
            if key == '전체(기준)' or not base:
                continue
            bear = key in BEAR or key in cpat.BEAR or key == '약세'
            res = []
            for h in ('h1', 'h2'):
                s_, b_ = x[h], base[h]
                if not s_ or not b_ or s_['n'] < 100:
                    res.append(None); continue
                ex = (b_['f20'] - s_['f20']) if bear else (s_['f20'] - b_['f20'])
                hb = (100 - b_['h20']) if bear else b_['h20']
                res.append((ex, s_['h20'] - hb))
                x[h]['ex'], x[h]['hd'] = round(ex, 2), round(s_['h20'] - hb, 1)
            if None in res:
                x['v'] = '보류'
            elif all(e > .5 and h > 2 for e, h in res):
                x['v'] = '유효'
            elif all(e < -.5 and h < -2 for e, h in res):
                x['v'] = '역효과'
            else:
                x['v'] = '약함'
    out['cut'] = cut
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', default=os.path.join(HERE, 'site'))
    ap.add_argument('--limit', type=int, default=0, help='시험용: 시장별 종목 수 제한')
    ap.add_argument('--sector-diff', action='store_true', help='자료원 분류가 고정표와 어떻게 다른지 미리 보기(승인 판단용, 아무것도 안 바꿈)')
    ap.add_argument('--update-sector-lock', action='store_true', help='섹터 고정표를 지금 분류로 갱신하고 끝냄(사용자 승인 후 로컬에서만)')
    ap.add_argument('--markets', default='KR,US')
    ap.add_argument('--ids', default='', help='시험용: 이 종목들(쉼표)만 더함(--limit 과 함께)')
    ap.add_argument('--days', type=int, default=730)
    ap.add_argument('--lstart', default='2000-01-01', help='엘리엇 주봉 등급(프라이머리·사이클)용 장기 시작일(고정 — 시작점에 따라 큰 등급 라벨이 바뀌지 않게, 국내는 자료원 한도 약 12년)')
    a = ap.parse_args()
    start = (dt.date.today() - dt.timedelta(days=a.days)).isoformat()
    global LSTART
    LSTART = a.lstart
    eh_prefetch()                                            # 규칙 버전이 바뀌었으면 옛 기록 날짜를 복원 대상으로(자료 받는 자리에서 바로 다시 셈)
    out = a.out
    if os.path.isdir(out):
        shutil.rmtree(out)
    shutil.copytree(os.path.join(HERE, 'web'), out)
    shutil.copy(os.path.join(HERE, 'elliott.py'), out)      # 화면 '파동 옮기기' 미리보기(브라우저 Pyodide)가 같은 엔진으로 다시 셈

    # 1) 주요 지표
    items = [{'id': f'IX:{k}', 'n': n, 'm': '지표', 's': g, 'g': g} for k, _, _, n, g in INDICES]
    bars = fetch_fdr([(f'IX:{k}', s) for k, src, s, _, _ in INDICES if src == 'fdr'], start, '지표(FDR)')
    bars.update(fetch_yf([(f'IX:{k}', s) for k, src, s, _, _ in INDICES if src == 'yf'], start, '지표(yf)', chunk=50))

    # 2) 종목
    for mk in a.markets.split(','):
        uni = kr_universe() if mk == 'KR' else us_universe()
        if a.sector_diff:
            lock_sectors(uni, mk, diff_only=True)
            continue
        lock_sectors(uni, mk, a.update_sector_lock)
        if a.update_sector_lock:
            continue
        if a.limit:
            uni = uni[:a.limit] + [x for x in uni if x['m'] == 'ETF' or (x.get('nq') and x['n'][:1] in 'AB')][:a.limit] \
                + [x for x in uni if x['id'] in a.ids.split(',')]
        log(mk, '종목', len(uni))
        ITEM.update({it['id']: it for it in uni})
        if mk == 'KR':
            bars.update(fetch_fdr([(it['id'], it['id'][3:]) for it in uni], start, 'KR'))
        else:
            bars.update(fetch_yf([(it['id'], it['id'][3:].replace('.', '-')) for it in uni], start, 'US', chunk=200, last=us_last_day()))
            # 나스닥 추가분은 유동성 필터
            keep = []
            for it in uni:
                b = bars.get(it['id']) or []
                if it.get('nq'):
                    tv = sum(x['close'] * x['volume'] for x in b[-20:]) / 20 if len(b) >= 20 else 0
                    if tv < NQ_MIN_TV or not b or b[-1]['close'] < NQ_MIN_PX:
                        bars.pop(it['id'], None); continue
                keep.append(it)
            log('나스닥 유동성 필터 후', sum(1 for x in keep if x.get('nq')), '종목 추가')
            uni = keep
        items += uni

    # 2-1) 공매도 비중 → 일봉에 sr(%) 붙임 (미국 FINRA, 국내 KRX 자격 있을 때)
    shorts = {}
    us_ids = [it['id'] for it in items if it['id'].startswith('US:')]
    kr_ids = [it['id'] for it in items if it['id'].startswith('KR:')]
    if us_ids:
        shorts.update({'US:' + k: v for k, v in fetch_finra_short([i[3:] for i in us_ids]).items()})
    if kr_ids:
        shorts.update({'KR:' + k: v for k, v in fetch_krx_short([i[3:] for i in kr_ids]).items()})
    for i, m in shorts.items():
        for b in bars.get(i) or []:
            if b['time'] in m:
                b['sr'] = m[b['time']]

    if a.update_sector_lock or a.sector_diff:
        return                                               # 고정표 갱신·미리 보기만 하고 끝

    ew_collect()

    # 3) 섹터지수 (ETF·지표 제외, 종목 2개 이상)
    groups = defaultdict(list)
    for it in items:
        if it['m'] not in ('ETF', '지표') and len(bars.get(it['id'], [])) > 60:
            groups[(it['id'][:2], it['s'])].append(it['id'])
    for n, ((mk, sname), ids) in enumerate(sorted(groups.items())):
        if len(ids) < 2:
            continue
        sid = f'SEC:{mk}{n}'
        bars[sid] = sector_index([bars[i] for i in ids])
        EW[sid] = elliott.analyze(bars[sid])
        EWL[sid] = (None, bars[sid], start)
        items.append({'id': sid, 'n': f'[섹터지수] {sname}', 'm': f'{mk} 섹터', 's': sname, 'k': len(ids)})

    # 3-1) 파동 시점 1년치 다시 세기(지수·섹터지수·섹터별 대장주, 여러 프로세스) — 나머지 종목은 매일 기록을 쌓음
    lead = {x for L in LEAD.values() for _, x in L}
    for k in [k for k in EWL if k[:2] in ('KR', 'US') and k not in lead]:
        e_ = EWL.pop(k)
        restore_submit(k, e_[0], e_[2])
    t0 = time.time()
    try:
        from concurrent.futures import ProcessPoolExecutor
        with ProcessPoolExecutor(max(2, (os.cpu_count() or 2)), initializer=_die_with_parent) as ex:
            for k, h in ex.map(ewh_one, [(k, b, d, st, EH_OLD.get(k, ())) for k, (b, d, st) in EWL.items()]):
                EWH[k] = h
    except Exception as e:
        log('파동 시점 기록 실패', e)
    log(f'파동 시점 다시 세기 {len(EWH)}개(지수·섹터지수·대장주 {len(lead)}) {time.time() - t0:.0f}초')
    if RFUT:                                                 # 규칙 버전이 바뀐 날: 옛 기록 날짜를 새 규칙으로 다시 센 결과
        t0, nr, nc, nf = time.time(), 0, 0, 0
        for k, f_ in RFUT.items():
            try:
                _, h = f_.result()
                EWH[k] = (EWH.get(k) or []) + h
                nr += 1; nc += len(h)
            except Exception as e:
                nf += 1
        _RP.shutdown()
        log(f'파동 기록 복원 {nr}종목 · {nc}시점 (실패 {nf}) 대기 {time.time() - t0:.0f}초')
    if EH_OLD:
        log(f'파동 기록 복원(대장주·지수·섹터지수 포함) {sum(1 for k in EH_OLD if EWH.get(k))}/{len(EH_OLD)}종목')
    ew_fallback(items)
    EHP = load_eh([it['id'] for it in items if it['id'] in EW])
    EHALL = {}

    # 4) 요약·검증·쓰기
    kept, samples, quality = [], {'KR': [], 'US': []}, defaultdict(list)
    last_day = {}
    # 오닐 시장 상태(지수): 한국 = 코스피(+코스닥), 미국 = S&P500(+나스닥)
    MS = {k: oneil.market_state(bars.get(f'IX:{k}') or []) for k in ('KS11', 'KQ11', 'GSPC', 'IXIC')}
    bear = {'KR': (MS['KS11'] or {}).get('st') not in ('상승 확인',), 'US': (MS['GSPC'] or {}).get('st') not in ('상승 확인',)}
    rsraw, rsetf, HALT = {}, {}, set()                       # HALT = 거래정지(최근 5일 거래량 0)
    CPT = []                                                 # 오늘 새 차트 패턴 [[id, 키, 엘리엇 비교]]
    GB = {}                                                  # 묶음 시계열용: id → (일봉, 지표, 오닐 신호)
    for it in items:
        b = bars.get(it['id']) or []
        mk, code = it['id'].split(':')
        sm, r = summary(b, 'KR' if mk == 'KR' else 'US') if b else (None, None)
        if not sm:
            if mk in ('KR', 'US'):
                quality['누락'].append(it['id'])
            continue
        fn = re.sub(r'[^A-Za-z0-9.\-]', '_', code)
        it['f'] = f'{mk}/{fn}'
        extra = {}
        if it['id'] in EW:                                   # 파동 시점 기록 = 직전 기록 + 이번 다시 세기 + 오늘
            today = b[-1]['time']
            eh = eh_merge(EHP.get(it['id']) or [], (EWH.get(it['id']) or []) + [(today, ew_trim(EW[it['id']]['lv'], start))])
            ep = os.path.join(out, 'data', 'eh', eh_path(it)) + '.json'
            os.makedirs(os.path.dirname(ep), exist_ok=True)
            EHALL[it['id']] = enc = eh_encode(eh)
            with open(ep, 'w') as f_:
                json.dump({'v': EW_VER, **enc}, f_, separators=(',', ':'), ensure_ascii=False)
            if it['id'] in EWS:                              # 파동 옮기기 미리보기용 주봉 상태
                wp = os.path.join(out, 'data', 'w', eh_path(it)) + '.json'
                os.makedirs(os.path.dirname(wp), exist_ok=True)
                ws_ = EWS[it['id']]
                if mk != 'KR':                               # 화면 json 은 소수 2자리로 반올림 → 미리보기가 빌드와 같게 정확한 고가·저가·종가
                    ws_ = dict(ws_, x={'h': [x_['high'] for x_ in b], 'l': [x_['low'] for x_ in b], 'c': [x_['close'] for x_ in b]})
                with open(wp, 'w') as f_:
                    json.dump(ws_, f_, separators=(',', ':'), ensure_ascii=False)
            if len(eh) > 1 or len(eh[0][0]) > 1:
                it['eh'] = 1                                 # 목록 표시: 파동 시점 기록 있음(화면이 차트를 열 때 data/eh/<f>.json 을 받음)
        omk = mk if mk in ('KR', 'US') else {'한국': 'KR', '미국': 'US'}.get(it.get('g')) if mk == 'IX' else None
        if omk:                                              # 오닐: 종목·ETF = 신호·패턴·RS, 한·미 지수 = 패턴
            ixk = {'KOSPI': 'KS11', 'KOSDAQ': 'KQ11', 'S&P500': 'GSPC', 'NASDAQ': 'IXIC'}.get(it['m'])   # 소속 지수(종목만) — 상대강도·지수 조정의 n배
            ixb_ = bars.get(f'IX:{ixk}') if ixk else None
            if mk != 'IX':
                osg = oneil.signals(b, ixb_)
                if it['m'] != 'ETF':
                    r['sigs'] = sorted(r['sigs'] + osg)      # 검증에 함께 넣음(종목만)
                extra['os'] = [[b[i]['time'], k] for i, k in osg]
                last = [x for x in osg if x[0] >= len(b) - 10]
                if last:
                    it['osl'] = [b[last[-1][0]]['time'], last[-1][1]]   # 최근 10거래일 마지막 오닐 신호
                (rsetf if it['m'] == 'ETF' else rsraw)[it['id']] = oneil.rs_raw([x['close'] for x in b])
                if it['m'] != 'ETF':
                    GB[it['id']] = (b, r, osg, ixb_)
            if mk in ('KR', 'US') and oneil.halted(b):
                HALT.add(it['id'])
            pat = oneil.base_now(b, bear[omk], ixb_)
            if pat:
                extra['pat'] = pat
                if it['m'] != 'ETF' and mk != 'IX' and it['id'] not in HALT and (cl_ := oneil.cup_left(pat)) is not None:
                    it['cup'] = cl_                          # 컵 찾기 목록: 남은 조건
                c_ = b[-1]['close']
                it['pk'] = [pat['k'], pat['st'], pat.get('gap'), pat['stg'], pat['pv'],
                            round((c_ / pat['pv'] - 1) * 100, 1), pat.get('bv'), pat.get('ok', 0), int(pat['ck'][0][1])]
                # [패턴, 상태, 피벗까지 %, n번째, 피벗, 피벗 대비 %, 돌파 거래량 %, 매수 조건 충족, 이전 상승 충족]
        if mk != 'SEC' and len(b) >= 60:                    # 차트 패턴(cpat.py) + 엘리엇 비교 — 종목 신호는 일일 검증에 넣음
            try:
                th_ = elliott.auto_th([x['high'] for x in b], [x['low'] for x in b], [x['close'] for x in b], 1.5, .02, .08)
                cps = cpat.detect(b, th_)
                cp_, cpk_ = cpat.summarize(b, cps, EW.get(it['id']))
                if cp_:
                    extra['cp'] = cp_
                if cpk_:
                    it['cpk'] = cpk_                         # [패턴키, 신호일, 엘리엇 비교, 근처 엘리엇 라벨, 지금 마이너, 지금 상태 일치/충돌]
                    if cpk_[1] == b[-1]['time']:
                        CPT.append([it['id'], cpk_[0], cpk_[2]])   # 오늘 새 패턴 → 엘리엇 비교별 성과 기록
                if mk in ('KR', 'US') and it['m'] != 'ETF':
                    r['sigs'] = sorted(r['sigs'] + [(p_['i'], cpat.sig_key(p_)) for p_ in cps])
                    if r:
                        adk_ = cpat.adx_d(b, cps, r)
                        if adk_:
                            it['adk'] = adk_                 # ADX+D 탭: [등급, 패턴, D일, 진입일, D ADX, D 부호ADX, 3일 Δ부호, 3일 ΔADX, 진입가, 진입 후 %, 경과일]
            except Exception as e:
                log('차트 패턴 실패', it['id'], e)
        if mk == 'IX' and code in MS and MS[code]:
            extra['ms'] = MS[code]['ev']
            it['ms'] = {k: v for k, v in MS[code].items() if k != 'ev'}
        if EW.get(it['id']):
            try:   # 엘리엇 원칙 위반 목록(사용자 12/12: 화면 해당 파동 구간에 '규칙 위반' 표시) — research/ew_check.py 와 같은 규칙, 일 종가
                ev_ = ewcheck.check(EW[it['id']]['lv'], [x['time'] for x in b], [x['close'] for x in b])
                if ev_:
                    extra['ev'] = ev_
            except Exception as e:
                log('원칙 검사 실패', it['id'], e)
            try:   # 하위 미분할 사유(사용자 12/12, 엔진 밖 계산): dup=1 구간 — 완료 = 그 구간 종가 지그재그 1% 다리 수, 진행 = 단위 다리 수
                nd_ = nodiv(EW[it['id']]['lv'], b)
                if nd_:
                    extra['nd'] = nd_
            except Exception as e:
                log('미분할 사유 실패', it['id'], e)
        write_bars(os.path.join(out, 'data', 'p', mk, fn + '.json'), b, 0 if mk == 'KR' else 2, EW.get(it['id']), extra)
        it.update(sm)
        it['wv'] = EW[it['id']]['cur'] if it['id'] in EW else []
        if mk == 'SEC':          # 섹터 순위 변동용: 1·5·20거래일 전 부호ADX (오늘 sa 와 같은 계산)
            L = len(b) - 1
            it['sah'] = [round(r['sgn'](L - k), 1) if L - k >= 0 and r['adx'][L - k] is not None else None for k in (1, 5, 20)]   # 등급별 현재 파동 [[등급, 표기, 시작일]] (큰 등급 먼저)
        if mk == 'IX':
            it['sp'] = [round(x['close'], 4) for x in b[-60:]]  # 홈 미니 차트
        if mk in ('KR', 'US') and it['m'] != 'ETF':
            samples[mk] += forward_stats(b, r)
            last_day[mk] = max(last_day.get(mk, ''), sm['d'])
        for f in sm['fl']:
            quality[f].append(it['id'])
        kept.append(it)
    import gzip                                               # 다음 빌드가 한 번에 받을 전 종목 파동 기록 묶음
    with open(os.path.join(out, 'data', 'eh_all.json.gz'), 'wb') as f_:
        f_.write(gzip.compress(json.dumps({'v': EW_VER, 'd': EHALL}, separators=(',', ':'), ensure_ascii=False).encode(), 6))
    # 기준일보다 오래된 종목(거래정지·데이터 지연)
    for it in kept:
        mk = it['id'][:2]
        if mk in last_day and it['d'] < last_day[mk]:
            it['fl'].append('지연'); quality['지연'].append(it['id'])

    # 오닐 RS(시장별 백분위 1~99) · 섹터 RS · 섹터 요약 · 시장 폭
    ek = oneil.pct_rank(rsetf)                               # ETF RS = ETF끼리 백분위
    for it in kept:
        if it['id'] in ek:
            it['rs'] = ek[it['id']]
    for mk in ('KR', 'US'):
        rk = oneil.pct_rank({k: v for k, v in rsraw.items() if k.startswith(mk + ':')})
        for it in kept:
            if it['id'] in rk:
                it['rs'] = rk[it['id']]
        mem = defaultdict(list)
        for it in kept:
            if it['id'].startswith(mk + ':') and it['m'] != 'ETF':
                mem[it['s']].append(it)
        sraw = {s_: sum(rsraw[x['id']] for x in v if rsraw.get(x['id']) is not None) / max(1, sum(1 for x in v if rsraw.get(x['id']) is not None)) for s_, v in mem.items()}
        srk = oneil.pct_rank(sraw)
        for it in kept:
            if it['id'].startswith(f'SEC:{mk}') and it['s'] in mem:
                v = mem[it['s']]
                lead = sorted((x for x in v if x.get('rs')), key=lambda x: -x['rs'])[:3]
                it['rs'] = srk.get(it['s'])
                it['ss'] = {'n': len(v), 'base': sum(1 for x in v if x.get('pk') and x['pk'][1] in ('형성 중', '피벗 아래')),
                            'brk': sum(1 for x in v if x.get('pk') and (x['pk'][1] == '매수 구간' or x['pk'][1].startswith('확장'))),
                            'fail': sum(1 for x in v if x.get('pk') and x['pk'][1] == '돌파 실패'),
                            'rs80': sum(1 for x in v if (x.get('rs') or 0) >= 80),
                            'lead': [[x['id'], x['n'], x['rs'], x.get('pk')] for x in lead]}
    # 오닐 5묶음 + 시계열(배포된 직전 기록에 오늘을 덧붙임, 없으면 최근 40영업일 다시 계산) + 3영업일 전후 변동 + 파동 3영업일 확정
    HIST = load_hist()
    for it in kept:
        if it['id'][:3] in ('KR:', 'US:') and it['m'] != 'ETF':
            pk = it.get('pk') or [None] * 9
            it['grp'] = oneil.letters(pk[1], pk[2], (it.get('osl') or [None, None])[1], it.get('rs'), '↑' in (it.get('rg') or ''),
                                      bool(pk[7]), it['id'] in HALT)
    GSTAT = {}
    for mk, ixid in (('KR', 'IX:KS11'), ('US', 'IX:GSPC')):
        days = [x['time'] for x in bars.get(ixid, [])]
        if not days:
            continue
        H = HIST['g'].setdefault(mk, {})
        H[days[-1]] = {it['id']: it['grp'] for it in kept if it['id'].startswith(mk + ':') and it.get('grp')}
        for d in [d for d in H if d < days[-HIST_KEEP:][0]]:   # 보관 기간보다 옛 날짜(지수 자료가 잘린 날의 잘못된 기록) 제거
            del H[d]
        need = [d for d in days[-HIST_BACK:-1] if d not in H]
        if need:
            log(f'오닐 묶음 기록 {mk}: {len(need)}영업일 다시 계산')
            ixb = bars[ixid]
            ids = [i_ for i_ in GB if i_.startswith(mk + ':')]
            tixm = {i_: {x['time']: n for n, x in enumerate(GB[i_][0])} for i_ in ids}
            for d in need:
                j = days.index(d)
                ms_ = oneil.market_state(ixb[:j + 1])
                bear_ = (ms_ or {}).get('st') != '상승 확인'
                st_, raw = {}, {}
                for i_ in ids:
                    b_, r_, osg_, ixs_ = GB[i_]
                    k_ = tixm[i_].get(d)
                    if k_ is None or k_ < 130:
                        continue
                    x = oneil.day_state(b_, [y['close'] for y in b_], r_['adx'], r_['dir'], osg_, k_, bear_, ixs_)
                    st_[i_], raw[i_] = x, x[3]
                rk_ = oneil.pct_rank(raw)
                H[d] = {i_: g for i_, x in st_.items() if (g := oneil.letters(x[0], x[1], x[2], rk_.get(i_), x[4], x[5], x[6]))}
        for d in sorted(H)[:-HIST_KEEP]:
            del H[d]
        dts = sorted(H)
        d3 = dts[-4] if len(dts) >= 4 else None              # 3영업일 전
        ids = [i_ for i_ in GB if i_.startswith(mk + ':')]
        closes = {i_: [y['close'] for y in GB[i_][0]] for i_ in ids}
        tix = {i_: {y['time']: n for n, y in enumerate(GB[i_][0])} for i_ in ids}
        GSTAT[mk] = oneil.group_stats(H, closes, tix)
        chg = {g: {'in': [], 'out': []} for g, _ in oneil.GROUPS}
        name = {it['id']: it['n'] for it in kept}
        for it in kept:
            if not it['id'].startswith(mk + ':') or it['id'] not in GB:
                continue
            now_g = it.get('grp', '')
            gi = {}
            for g in now_g:                                  # 편입일·경과 영업일·편입 후 수익률
                p_ = len(dts) - 1
                while p_ > 0 and g in H[dts[p_ - 1]].get(it['id'], ''):
                    p_ -= 1
                ent = dts[p_]
                c0 = closes[it['id']][tix[it['id']][ent]] if ent in tix[it['id']] else None
                gi[g] = [ent, len(dts) - 1 - p_, round((it['c'] / c0 - 1) * 100, 1) if c0 else None, p_ == 0]
            if gi:
                it['gi'] = gi
            if d3:
                old = H[d3].get(it['id'], '')
                it['g3'] = old
                i3 = tix[it['id']].get(d3)
                if i3 is not None and closes[it['id']][i3]:
                    it['c3'] = round((it['c'] / closes[it['id']][i3] - 1) * 100, 1)
                for g in now_g:
                    if g not in old:
                        chg[g]['in'].append([it['id'], it['n']])
                for g in old:
                    if g not in now_g:
                        chg[g]['out'].append([it['id'], it['n'], now_g])
        GSTAT[mk]['chg'] = chg
        GSTAT[mk]['d3'] = d3
    # 파동 3영업일 확정: 마이너(없으면 첫 일봉 등급) 진행 중 라벨·시작일이 3영업일 전과 같거나, 시작이 3영업일 이전
    W_ = HIST['w']
    today_w = {}
    for it in kept:
        cur = {deg: (lab, st) for deg, lab, st in it.get('wv') or []}
        c_ = cur.get('마이너') or cur.get('마이뉴트')
        if c_:
            today_w[it['id']] = list(c_)
    dref = max((x['time'] for x in bars.get('IX:KS11', [])[-1:]), default=None)
    for mk, ixid in (('KR', 'IX:KS11'), ('US', 'IX:GSPC')):
        days = [x['time'] for x in bars.get(ixid, [])]
        if days:
            W_[days[-1]] = {**W_.get(days[-1], {}), **{k: v for k, v in today_w.items() if k.startswith(mk + ':')}}
    for d in sorted(W_)[:-8]:
        del W_[d]
    for it in kept:
        c_ = today_w.get(it['id'])
        if not c_:
            continue
        mk = 'KR' if it['id'].startswith(('KR:', 'SEC:KR')) or it.get('g') == '한국' else 'US'
        days = [x['time'] for x in bars.get('IX:KS11' if mk == 'KR' else 'IX:GSPC', [])]
        d3 = days[-4] if len(days) >= 4 else None
        prev = W_.get(d3, {}).get(it['id']) if d3 else None
        if prev:   # 11/28 이전 기록(엘리엇 원저 표기: 마이너 I~V·마이뉴트 1~5) → 표준 표기로 바꿔 비교
            minute = c_[0] in elliott.DEG['마이뉴트'][0] + elliott.DEG['마이뉴트'][1]
            ro = ['I', 'II', 'III', 'IV', 'V']
            if not minute and prev[0] in ro:
                prev = [str(ro.index(prev[0]) + 1), prev[1]]
            elif minute and prev[0] in '12345' and len(prev[0]) == 1:
                prev = [elliott.DEG['마이뉴트'][0][int(prev[0]) - 1], prev[1]]
        old_enough = d3 is not None and c_[1] <= d3
        stable = (prev == c_) if prev else None
        it['wst'] = [c_[0], c_[1], 1 if (stable or (stable is None and old_enough)) else 0, prev[0] if prev and prev != c_ else None]
    save_hist(out, HIST)
    CPX = cp_hist(out, CPT, bars, kept)
    MKT = {}
    for mk, (a_, b_) in (('KR', ('KS11', 'KQ11')), ('US', ('GSPC', 'IXIC'))):
        ser = [bars[it['id']] for it in kept if it['id'].startswith(mk + ':') and it['m'] != 'ETF' and it['id'] in bars]
        MKT[mk] = {'main': {k: v for k, v in (MS[a_] or {}).items() if k != 'ev'}, 'sub': {k: v for k, v in (MS[b_] or {}).items() if k != 'ev'},
                   'br': oneil.breadth(ser), 'grp': GSTAT.get(mk)}
    now = dt.datetime.now(dt.timezone.utc).isoformat(timespec='minutes')
    with open(os.path.join(out, 'data', 'ew_pins.json'), 'w') as f:   # 이번 빌드에 쓴 고정점(화면: 반영됨/대기 구분)
        json.dump(PINS, f, separators=(',', ':'), ensure_ascii=False)
    with open(os.path.join(out, 'data', 'universe.json'), 'w') as f:
        json.dump({'updated': now, 'mkt': MKT, 'items': kept}, f, separators=(',', ':'), ensure_ascii=False)
    stock_n = {mk: sum(1 for it in items if it['id'].startswith(mk + ':')) for mk in ('KR', 'US')}
    val = {'updated': now, 'base': last_day,
           'quality': {k: {'n': len(v), 'ids': v[:40]} for k, v in quality.items()},
           'coverage': {mk: {'ok': sum(1 for it in kept if it['id'].startswith(mk + ':')), 'all': stock_n[mk]} for mk in stock_n},
           'stats': {mk: agg(s) for mk, s in samples.items()}, 'cpx': CPX}
    with open(os.path.join(out, 'data', 'sector_check.json'), 'w', encoding='utf-8') as f:   # 섹터 고정 점검(자료원과 다른 종목 수)
        json.dump({'updated': now, **SECTOR_CHECK}, f, ensure_ascii=False)
    with open(os.path.join(out, 'data', 'validation.json'), 'w') as f:
        json.dump(val, f, separators=(',', ':'), ensure_ascii=False)
    log('완료', len(kept), '/', len(items), '→', out, '| 품질', {k: len(v) for k, v in quality.items()})
    miss = sum(stock_n.values()) - sum(v['ok'] for v in val['coverage'].values())
    if sum(stock_n.values()) and miss > sum(stock_n.values()) * .2:
        sys.exit('데이터 누락이 20%를 넘음 — 배포 중단')


if __name__ == '__main__':
    main()
