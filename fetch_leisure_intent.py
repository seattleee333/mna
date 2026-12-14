"""임시: 레저·숙박 사업 확장 의사가 공시로 드러난 회사 찾기
1) 주주총회소집공고 중 정관 사업목적 추가에 숙박·야영장 등이 들어간 건 (최근 13개월)
2) 신규시설투자 공시 중 리조트·숙박·캠핑 관련 (최근 3년)"""
import io, json, os, re, time, zipfile
from datetime import date, timedelta
from concurrent.futures import ThreadPoolExecutor
import requests

KEY = os.environ["DART_API_KEY"]
B = "https://opendart.fss.or.kr/api/"
OUT = "intent_out"
os.makedirs(OUT, exist_ok=True)
S = requests.Session()
calls = [0]
DEADLINE = time.time() + 60 * int(os.environ.get("MINUTES", "150"))


def api(path, **p):
    p["crtfc_key"] = KEY
    for i in range(3):
        try:
            calls[0] += 1
            r = S.get(B + path, params=p, timeout=90)
            return r.json() if path.endswith(".json") else r.content
        except Exception:
            time.sleep(2 * (i + 1))
    return {} if path.endswith(".json") else b""


def text_of(html):
    s = re.sub(r"(?is)<(script|style).*?</\1>", "", html)
    s = re.sub(r"(?i)</(tr|p|title|h\d|li|div)>|<br\s*/?>", "\n", s)
    s = re.sub(r"(?i)</t[dh]>", "\t", s)
    s = re.sub(r"<[^>]+>", "", s)
    for a, b in (("&nbsp;", " "), ("&amp;", "&"), ("&lt;", "<"), ("&gt;", ">"), ("&cr;", "\n")):
        s = s.replace(a, b)
    s = re.sub(r"[ 　]+", " ", s)
    return re.sub(r"\n\s*\n+", "\n", s)


def doc_text(rcept):
    b = api("document.xml", rcept_no=rcept)
    try:
        zz = zipfile.ZipFile(io.BytesIO(b))
    except Exception:
        return ""
    t = ""
    for nm in zz.namelist():
        raw = zz.read(nm)
        for enc in ("utf-8", "euc-kr", "cp949"):
            try:
                t += text_of(raw.decode(enc)) + "\n"
                break
            except UnicodeDecodeError:
                continue
    return t


def sweep(start, end, **kw):
    out, d = [], start
    while d <= end and time.time() < DEADLINE:
        e = min(d + timedelta(days=87), end)
        page = 1
        while True:
            j = api("list.json", bgn_de=d.strftime("%Y%m%d"), end_de=e.strftime("%Y%m%d"), page_no=page, page_count=100, **kw)
            out += j.get("list") or []
            if page >= int(j.get("total_page") or 1):
                break
            page += 1
        d = e + timedelta(days=1)
    return out


today = date.today()
LEIS = r"야영장|캠핑|글램핑|카라반|오토캠핑|관광숙박|휴양\s?콘도|콘도미니엄|호텔업|숙박업|숙박시설|리조트|골프장|유원시설|테마파크|관광지\s?개발|관광단지|체험\s?농장|관광농원|펜션|수련원|연수원"
LRX = re.compile(LEIS)

# 1) 신규시설투자 (거래소 공시)
ins = sweep(today - timedelta(days=3 * 365), today, pblntf_ty="I")
inv = [r for r in ins if "신규시설투자" in r["report_nm"] and "철회" not in r["report_nm"]]
print("거래소공시", len(ins), "신규시설투자", len(inv), "호출", calls[0])


def inv_check(r):
    if time.time() > DEADLINE:
        return None
    try:
        return _inv_check(r)
    except Exception as e:
        print("오류", r.get("rcept_no"), repr(e)[:100])
        return None


def _inv_check(r):
    t = doc_text(r["rcept_no"])
    head = t[:6000]
    hits = sorted(set(LRX.findall(head)))
    if not hits:
        return None
    def grab(lab):
        m = re.search("(?:" + lab + r")[^\n]{0,6}\t?\s*([^\n\t]{2,120})", head)
        return m.group(1).strip() if m else ""
    return {"corp": r["corp_name"], "stock": r.get("stock_code", ""), "dt": r["rcept_dt"], "report": r["report_nm"].strip(),
            "rcept_no": r["rcept_no"], "hits": hits, "what": grab(r"투자구분|투자\s?내용|투자\s?대상"), "amt": grab(r"투자금액"),
            "pur": grab(r"투자목적"), "period": grab(r"투자기간"), "snip": re.sub(r"\s+", " ", head[:1500])}


with ThreadPoolExecutor(5) as ex:
    invh = [x for x in ex.map(inv_check, inv) if x]
print("레저 관련 신규시설투자", len(invh), "호출", calls[0])

# 2) 주주총회소집공고: 정관 사업목적 추가
agm = sweep(today - timedelta(days=395), today, pblntf_ty="E")
agm = [r for r in agm if "주주총회소집공고" in r["report_nm"] and r.get("corp_cls") in ("Y", "K", "N")]
print("소집공고", len(agm), "호출", calls[0])


def agm_check(r):
    if time.time() > DEADLINE:
        return None
    try:
        return _agm_check(r)
    except Exception as e:
        print("오류", r.get("rcept_no"), repr(e)[:100])
        return None


def _agm_check(r):
    t = doc_text(r["rcept_no"])
    out = []
    # 정관 변경 표의 '변경 후' 쪽에 새로 들어간 사업목적 줄만 본다: 같은 줄에 '추가|신설|신규' 표기가 있거나, 변경 전 칸이 비어 있는 행
    for m in LRX.finditer(t):
        line_s = t.rfind("\n", 0, m.start()) + 1
        line_e = t.find("\n", m.end())
        line = t[line_s:line_e if line_e > 0 else None]
        ctx = t[max(0, line_s - 300):m.end() + 300]
        if not re.search(r"정\s?관|사업\s?목적|목\s?적", t[max(0, m.start() - 3000):m.start()]):
            continue
        if re.search(r"추가|신설|신규|사업\s?목적\s?추가|사업영역\s?확대|사업다각화", ctx):
            out.append(re.sub(r"\s+", " ", ctx)[:400])
        if len(out) >= 3:
            break
    if not out:
        return None
    return {"corp": r["corp_name"], "stock": r.get("stock_code", ""), "dt": r["rcept_dt"], "report": r["report_nm"].strip(),
            "rcept_no": r["rcept_no"], "hits": sorted(set(LRX.findall(" ".join(out)))), "ctx": out}


with ThreadPoolExecutor(5) as ex:
    agmh = [x for x in ex.map(agm_check, agm) if x]
print("정관 레저 목적 추가 후보", len(agmh), "호출", calls[0])
json.dump({"inv": invh, "agm": agmh, "n_inv": len(inv), "n_agm": len(agm), "calls": calls[0]},
          open(f"{OUT}/intent.json", "w", encoding="utf-8"), ensure_ascii=False)
print("완료")
