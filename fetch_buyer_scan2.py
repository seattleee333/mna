"""임시: 인수 후보 스캔 2단계 - 외감 후보 감사보고서 요약 + 최근 3년 상장사 유형자산·영업 양수 공시 중 레저 관련"""
import io, json, os, re, time, zipfile
from datetime import date, timedelta
from concurrent.futures import ThreadPoolExecutor
import requests

KEY = os.environ["DART_API_KEY"]
B = "https://opendart.fss.or.kr/api/"
OUT = "buyer_out"
S = requests.Session()
calls = [0]
DEADLINE = time.time() + 60 * int(os.environ.get("MINUTES", "120"))
prev = json.load(open("prev_buyers.json", encoding="utf-8"))
os.makedirs(OUT, exist_ok=True)
json.dump(prev, open(f"{OUT}/buyers.json", "w", encoding="utf-8"), ensure_ascii=False)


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


def fin_from_audit(t):
    u = re.search(r"\(?\s*단위\s*:\s*(원|천원|백만원)", t)
    mult = {"원": 1, "천원": 1e3, "백만원": 1e6}[u.group(1)] if u else 1

    def first(label_rx, after_rx):
        a = re.search(after_rx, t)
        seg = t[a.start():a.start() + 40000] if a else t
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


LEIS_NAME = re.compile(r"리조트|레저|관광|호텔|콘도|골프|컨트리|씨씨|CC|캠핑|글램핑|카라반|캠프|테마파크|파크|랜드|월드|휴양|연수원|수련|힐링|숲|수목원|농원|목장|승마|체험|파주|숙박|스테이|펜션|밸리|빌리지|스키|워터|아쿠아|온천|스파|곤돌라", re.I)
targets = [a for a in prev["aud"] if not (a.get("induty") or "").startswith("68") or LEIS_NAME.search(a["name"]) or "파주" in (a.get("adres") or "")]
print("외감 상세 대상", len(targets))


def latest_audit(a):
    j = api("list.json", corp_code=a["corp_code"], bgn_de=(date.today() - timedelta(days=500)).strftime("%Y%m%d"), pblntf_ty="F", page_count=20)
    for r in j.get("list") or []:
        if "감사보고서" in r["report_nm"]:
            return r
    return None


def aud_detail(a):
    if time.time() > DEADLINE:
        return a["corp_code"], {}
    r = latest_audit(a)
    if not r:
        return a["corp_code"], {}
    t = doc_text(r["rcept_no"])
    return a["corp_code"], {"rcept_no": r["rcept_no"], "rcept_dt": r["rcept_dt"], "report": r["report_nm"].strip(),
                            "fin": fin_from_audit(t) if t else {}, "ov": overview(t) if t else ""}


with ThreadPoolExecutor(5) as ex:
    audd = dict(ex.map(aud_detail, targets))
print("외감 상세 완료", sum(1 for v in audd.values() if v), "호출", calls[0])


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
majors = sweep(today - timedelta(days=3 * 365), today, pblntf_ty="B")
print("주요사항보고서", len(majors), "호출", calls[0])
acq = [r for r in majors if re.search(r"유형자산\s?양수|영업\s?양수", r["report_nm"]) and "철회" not in r["report_nm"]]
print("유형자산·영업 양수", len(acq))
LEIS = re.compile(r"리조트|골프|캠핑|글램핑|카라반|호텔|콘도|연수원|휴양|숙박|테마파크|레저|관광|수련원|펜션|야영장|스키|워터파크|힐링|수목원|농원|목장")


def acq_check(r):
    if time.time() > DEADLINE:
        return None
    t = doc_text(r["rcept_no"])
    head = t[:8000]
    hits = sorted(set(LEIS.findall(head)))
    if not hits:
        return None
    amt = re.search(r"(양수\s?금액|양수가액|양수\s?가액)[^\d]{0,30}([\d,]{5,})", head)
    tgt = re.search(r"(자산\s?구분|자산명|양수\s?대상|양수\s?영업)[^\n]{0,6}\t?\s*([^\n\t]{2,80})", head)
    loc = re.search(r"(소재지|소\s?재\s?지)[^\n]{0,4}\t?\s*([^\n\t]{2,80})", head)
    pur = re.search(r"(양수\s?목적)[^\n]{0,4}\t?\s*([^\n\t]{2,120})", head)
    return {"corp": r["corp_name"], "stock": r.get("stock_code", ""), "cls": r.get("corp_cls"), "dt": r["rcept_dt"],
            "report": r["report_nm"].strip(), "rcept_no": r["rcept_no"], "hits": hits,
            "amt": amt.group(2) if amt else "", "tgt": tgt.group(2).strip() if tgt else "",
            "loc": loc.group(2).strip() if loc else "", "pur": pur.group(2).strip() if pur else ""}


with ThreadPoolExecutor(5) as ex:
    acqh = [x for x in ex.map(acq_check, acq) if x]
print("레저 관련 양수", len(acqh), "호출", calls[0])
json.dump({"audd": audd, "acq": acqh, "n_acq": len(acq), "calls": calls[0]}, open(f"{OUT}/buyers2.json", "w", encoding="utf-8"), ensure_ascii=False)
print("완료")
