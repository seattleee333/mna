"""임시: 여행업 법인(공개자료 등록)의 최근 보고서에서 숙박시설 보유·운영 흔적 찾기"""
import io, json, os, re, time, zipfile
from concurrent.futures import ThreadPoolExecutor
import requests
KEY = os.environ["DART_API_KEY"]; B = "https://opendart.fss.or.kr/api/"; S = requests.Session()
os.makedirs("lodging_out", exist_ok=True)

def api(path, **p):
    p["crtfc_key"] = KEY
    for i in range(3):
        try:
            r = S.get(B + path, params=p, timeout=90)
            return r.json() if path.endswith(".json") else r.content
        except Exception:
            time.sleep(2)
    return {} if path.endswith(".json") else b""

def text_of(html):
    s = re.sub(r"(?is)<(script|style).*?</\1>", "", html)
    s = re.sub(r"(?i)</(tr|p|title|h\d|li|div)>|<br\s*/?>", "\n", s); s = re.sub(r"(?i)</t[dh]>", "\t", s)
    s = re.sub(r"<[^>]+>", "", s)
    for a, b in (("&nbsp;", " "), ("&amp;", "&"), ("&lt;", "<"), ("&gt;", ">")): s = s.replace(a, b)
    return re.sub(r"\n\s*\n+", "\n", re.sub(r"[ 　]+", " ", s))

def doc_text(rc):
    try: zz = zipfile.ZipFile(io.BytesIO(api("document.xml", rcept_no=rc)))
    except Exception: return ""
    t = ""
    for nm in zz.namelist():
        raw = zz.read(nm)
        for enc in ("utf-8", "euc-kr", "cp949"):
            try: t += text_of(raw.decode(enc)) + "\n"; break
            except UnicodeDecodeError: continue
    return t

LOD = re.compile(r"호텔|리조트|콘도|숙박|펜션|게스트하우스|호스텔|레지던스|글램핑|캠핑|연수원")
CTX = re.compile(r"종속|관계기업|유형자산|투자부동산|토지|건물|운영|보유|취득|소유|객실|매출")
def one(c):
    reps = []
    for ty in ("A", "F"):
        j = api("list.json", corp_code=c["corp_code"], bgn_de="20230101", pblntf_ty=ty, page_count=20)
        reps += [r for r in j.get("list") or [] if r["report_nm"].startswith("사업보고서") or ("감사보고서" in r["report_nm"])]
    if not reps:
        return {**c, "report": None}
    reps.sort(key=lambda r: (not r["report_nm"].startswith("사업보고서"), r["rcept_dt"]), reverse=False)
    biz = [r for r in reps if r["report_nm"].startswith("사업보고서")]
    aud = [r for r in reps if "감사보고서" in r["report_nm"]]
    use = sorted(biz, key=lambda r: r["rcept_dt"])[-1] if biz else sorted(aud, key=lambda r: r["rcept_dt"])[-1]
    t = doc_text(use["rcept_no"])
    hits = []
    for m in LOD.finditer(t):
        ctx = t[max(0, m.start() - 150):m.end() + 150]
        if CTX.search(ctx):
            hits.append(re.sub(r"\s+", " ", ctx))
    # 같은 문맥 중복 제거
    uniq = []
    for h in hits:
        if not any(h[60:200] in u for u in uniq): uniq.append(h)
    return {**c, "report": use["report_nm"].strip(), "rcept_no": use["rcept_no"], "rcept_dt": use["rcept_dt"], "n_hits": len(hits), "hits": uniq[:25]}

cs = json.load(open("travel_in.json", encoding="utf-8"))
with ThreadPoolExecutor(5) as ex: res = list(ex.map(one, cs))
json.dump(res, open("lodging_out/lodging.json", "w", encoding="utf-8"), ensure_ascii=False)
print("완료", len(res), sum(1 for r in res if r.get("report")), sum(1 for r in res if r.get("n_hits")))
