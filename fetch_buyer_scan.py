"""임시: 레저·숙박 자산 인수 후보 스캔 (상장사 전체 + 외부감사 법인 이름 필터 + 최근 레저 자산 취득 공시)
대상 자산 정보는 코드에 넣지 않음. 결과는 임시 브랜치로만 전달."""
import io, json, os, re, time, zipfile
from datetime import date, timedelta
from concurrent.futures import ThreadPoolExecutor
import requests

KEY = os.environ["DART_API_KEY"]
B = "https://opendart.fss.or.kr/api/"
OUT = "buyer_out"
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
    """corp_code 없이 list.json 을 88일 창으로 훑는다"""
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

# 1) 회사 고유번호 목록
z = zipfile.ZipFile(io.BytesIO(api("corpCode.xml")))
xml = z.read(z.namelist()[0]).decode("utf-8")
allc = {}
for m in re.finditer(r"<list>(.*?)</list>", xml, re.S):
    g = dict(re.findall(r"<(\w+)>(.*?)</\1>", m.group(1)))
    allc[g["corp_code"]] = g
listed = [g for g in allc.values() if g.get("stock_code", "").strip()]
print("상장 코드", len(listed))

# 2) 최근 13개월 감사보고서 제출 법인 (외부감사 대상)
aud = sweep(today - timedelta(days=395), today, pblntf_ty="F")
audc = {}
for r in aud:
    if "감사보고서" in r["report_nm"] and r.get("corp_cls") == "E":
        audc.setdefault(r["corp_code"], r)  # 최신순이므로 첫 건이 최근
print("감사보고서 제출 비상장", len(audc), "호출", calls[0])

NAME_RE = re.compile(r"리조트|레저|관광|호텔|콘도|골프|컨트리|씨씨|CC|캠핑|글램핑|카라반|캠프|아웃도어|테마파크|랜드|파크|월드|휴양|연수원|수련|힐링|숲|수목원|농원|목장|승마|체험|파주|숙박|스테이|펜션|여행|투어|트래블|밸리|빌리지|약과|한과|제과|베이커리|카페|커피|레스토랑|외식|스키|워터|아쿠아|온천|스파|개발", re.I)
aud_pick = [c for c in audc if NAME_RE.search(allc.get(c, {}).get("corp_name", "") or audc[c]["corp_name"])]
print("외감 이름 후보", len(aud_pick))


def company(cc):
    j = api("company.json", corp_code=cc)
    return cc, (j if j.get("status") == "000" else None)


with ThreadPoolExecutor(6) as ex:
    info = dict(ex.map(company, [g["corp_code"] for g in listed] + aud_pick))
print("기업개황", len(info), "호출", calls[0])

TARGET = ("55", "911", "912", "752", "6812", "107", "5622", "01", "02", "856", "90")
keep_aud = []
for cc in aud_pick:
    j = info.get(cc)
    if not j:
        continue
    ind = j.get("induty_code") or ""
    adr = j.get("adres") or ""
    if ind.startswith(TARGET) or "파주" in adr:
        keep_aud.append(cc)
print("외감 업종·지역 통과", len(keep_aud))


def fin_from_audit(t):
    u = re.search(r"\(?\s*단위\s*:\s*(원|천원|백만원)", t)
    mult = {"원": 1, "천원": 1e3, "백만원": 1e6}[u.group(1)] if u else 1

    def first(label_rx, after_rx):
        a = re.search(after_rx, t)
        seg = t[a.start():a.start() + 30000] if a else t
        m = re.search(r"(?:^|\n)[^\n\d]{0,12}(?:" + label_rx + r")[^\n\d]{0,25}\t?\s*\(?([\d,]{4,})", seg)
        return round(int(m.group(1).replace(",", "")) * mult / 1e8, 1) if m else None
    return {
        "assets": first(r"자\s?산\s?총\s?계", r"재\s?무\s?상\s?태\s?표"),
        "equity": first(r"자\s?본\s?총\s?계", r"재\s?무\s?상\s?태\s?표"),
        "cash": first(r"현금및현금성자산|현금 및 현금성자산", r"재\s?무\s?상\s?태\s?표"),
        "rev": first(r"매\s?출\s?액|영\s?업\s?수\s?익|수\s?익\s?\(\s?매\s?출\s?액\s?\)|매\s?출", r"손\s?익\s?계\s?산\s?서|포\s?괄\s?손\s?익"),
        "op": first(r"영\s?업\s?이\s?익|영\s?업\s?손\s?실|영\s?업\s?손\s?익", r"손\s?익\s?계\s?산\s?서|포\s?괄\s?손\s?익"),
    }


def overview(t):
    m = re.search(r"(회사의\s?개요|일반\s?사항|일반적\s?사항)", t)
    if not m:
        return ""
    s = re.sub(r"\s+", " ", t[m.end():m.end() + 900])
    return re.split(r"\s2\.\s", s)[0][:400]


def aud_detail(cc):
    if time.time() > DEADLINE:
        return cc, {}
    r = audc[cc]
    t = doc_text(r["rcept_no"])
    return cc, {"rcept_no": r["rcept_no"], "rcept_dt": r["rcept_dt"], "report": r["report_nm"].strip(),
                "fin": fin_from_audit(t) if t else {}, "ov": overview(t) if t else ""}


with ThreadPoolExecutor(5) as ex:
    audd = dict(ex.map(aud_detail, keep_aud))
print("외감 상세", len(audd), "호출", calls[0])

# 3) 최근 3년 상장사의 레저·숙박 자산 취득 공시
LEIS = re.compile(r"리조트|골프|캠핑|글램핑|카라반|호텔|콘도|연수원|휴양|숙박|테마파크|레저|관광|수련원|펜션|야영장|스키|워터파크|힐링|수목원")
majors = sweep(today - timedelta(days=3 * 365), today, pblntf_ty="B")
acq = [r for r in majors if re.search(r"유형자산\s?양수|타법인\s?주식\s?및\s?출자증권\s?취득|영업\s?양수", r["report_nm"])]
print("취득 공시", len(acq), "호출", calls[0])


def acq_check(r):
    if time.time() > DEADLINE:
        return None
    t = doc_text(r["rcept_no"])
    head = t[:6000]
    hits = sorted(set(LEIS.findall(head)))
    if not hits:
        return None
    m = re.search(r"(취득|양수)\s?(금액|가액)[^\d]{0,30}([\d,]{5,})", head)
    tgt = re.search(r"(회사명|양수\s?대상|자산\s?구분|자산명)[^\n]{0,4}\t?\s*([^\n\t]{2,60})", head)
    sn = re.sub(r"\s+", " ", head[:900])
    return {"corp": r["corp_name"], "stock": r.get("stock_code", ""), "cls": r.get("corp_cls"), "dt": r["rcept_dt"],
            "report": r["report_nm"].strip(), "rcept_no": r["rcept_no"], "hits": hits,
            "amt": m.group(3) if m else "", "tgt": tgt.group(2).strip() if tgt else "", "snip": sn}


with ThreadPoolExecutor(5) as ex:
    acqh = [x for x in ex.map(acq_check, acq) if x]
print("레저 관련 취득", len(acqh), "호출", calls[0])

res = {
    "built": today.isoformat(),
    "listed": [{"corp_code": g["corp_code"], "stock": g["stock_code"].strip(), "name": g["corp_name"],
                "induty": (info.get(g["corp_code"]) or {}).get("induty_code"), "adres": (info.get(g["corp_code"]) or {}).get("adres"),
                "hm": (info.get(g["corp_code"]) or {}).get("hm_url"), "cls": (info.get(g["corp_code"]) or {}).get("corp_cls")} for g in listed],
    "aud": [{"corp_code": cc, "name": (info.get(cc) or {}).get("corp_name") or audc[cc]["corp_name"], "induty": (info.get(cc) or {}).get("induty_code"),
             "adres": (info.get(cc) or {}).get("adres"), "hm": (info.get(cc) or {}).get("hm_url"), "ceo": (info.get(cc) or {}).get("ceo_nm"),
             "est": (info.get(cc) or {}).get("est_dt"), **audd.get(cc, {})} for cc in keep_aud],
    "acq": acqh,
    "calls": calls[0],
}
json.dump(res, open(f"{OUT}/buyers.json", "w", encoding="utf-8"), ensure_ascii=False)
print("완료 호출", calls[0])
