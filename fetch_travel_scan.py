"""임시: 공개자료에 등록된 여행업 법인 목록과 최근 보고서 사업내용(인바운드 언급 여부) 정리"""
import io, json, os, re, zipfile
from concurrent.futures import ThreadPoolExecutor
import requests

KEY = os.environ["DART_API_KEY"]
B = "https://opendart.fss.or.kr/api/"
OUT = "travel_out"
os.makedirs(OUT, exist_ok=True)
S = requests.Session()

NAME_RE = re.compile(r"여행|투어|트래블|트레블|트립|관광|tour|travel|trip|노랑풍선|레드캡|세중|야놀자|놀유니버스|여기어때|인터파크|마이리얼트립|웹투어|온누리|자유투어", re.I)
INB = [
    ("인바운드", r"인\s?바운드|inbound|In-bound"),
    ("외국인 관광객", r"외국인\s?(관광객|여행객|단체|개별|고객|관광|손님)|외래\s?관광객|방한\s?(관광|외국인|객|시장|여행)|방한객"),
    ("국가별", r"(중국|일본|동남아|베트남|대만|무슬림|중화권)\s?(인\s?)?(단체\s?)?(관광객|여행객|인바운드|전담)"),
    ("전담여행사", r"전담\s?여행사|외래관광객\s?유치|우수\s?여행사"),
]


def api(path, **p):
    p["crtfc_key"] = KEY
    for _ in range(3):
        try:
            r = S.get(B + path, params=p, timeout=60)
            if path.endswith(".json"):
                return r.json()
            return r.content
        except Exception:
            continue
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


z = zipfile.ZipFile(io.BytesIO(api("corpCode.xml")))
xml = z.read(z.namelist()[0]).decode("utf-8")
cands = []
for m in re.finditer(r"<list>(.*?)</list>", xml, re.S):
    g = dict(re.findall(r"<(\w+)>(.*?)</\1>", m.group(1)))
    if NAME_RE.search(g.get("corp_name", "")):
        cands.append(g)
print("이름 후보", len(cands))


def company(c):
    j = api("company.json", corp_code=c["corp_code"])
    if j.get("status") != "000":
        return None
    return j


with ThreadPoolExecutor(6) as ex:
    infos = list(ex.map(company, cands))
corps = []
for c, j in zip(cands, infos):
    if not j:
        continue
    ind = j.get("induty_code") or ""
    if ind.startswith("752"):
        corps.append({"corp_code": c["corp_code"], "name": j.get("corp_name"), "stock": c.get("stock_code", "").strip(),
                      "cls": j.get("corp_cls"), "induty": ind, "ceo": j.get("ceo_nm"), "adres": j.get("adres"),
                      "hm": j.get("hm_url"), "est": j.get("est_dt"), "acc_mt": j.get("acc_mt"), "jurir": j.get("jurir_no"),
                      "bizr": j.get("bizr_no")})
print("여행업 법인", len(corps))


def pick_section(t, kind):
    if kind == "biz":
        m = re.search(r"사업의\s?개요", t[3000:])
        if m:
            i = 3000 + m.start()
            return t[i:i + 2500]
    m = re.search(r"회사의\s?개요|일반\s?사항|일반적\s?사항", t)
    if m:
        return t[m.start():m.start() + 1200]
    return ""


def revenue(t):
    u = re.search(r"\(?단위\s?:\s?(원|천원|백만원)", t)
    m = re.search(r"\n\s*(?:Ⅰ\.|I\.|1\.)?\s*(매\s?출\s?액|영\s?업\s?수\s?익|수\s?익\s?\(매출액\)|매출)\s*(?:\(주[\d,\s]+\))?\s*\t?\n?\s*([\d,]{5,})", t)
    if not m:
        return None
    v = int(m.group(2).replace(",", ""))
    unit = u.group(1) if u else "원"
    mult = {"원": 1, "천원": 1e3, "백만원": 1e6}[unit]
    return round(v * mult / 1e8, 1)  # 억원


def detail(c):
    reps = []
    for page in (1, 2):
        j = api("list.json", corp_code=c["corp_code"], bgn_de="20230101", page_no=page, page_count=100, last_reprt_at="Y")
        reps += j.get("list") or []
        if page >= int(j.get("total_page") or 1):
            break
    biz = [r for r in reps if r["report_nm"].startswith("사업보고서")]
    aud = [r for r in reps if "감사보고서" in r["report_nm"] and "연결" not in r["report_nm"]]
    use, kind = (biz[0], "biz") if biz else ((aud[0], "aud") if aud else (None, None))
    c["n_reports"] = len(reps)
    if not use:
        return c
    c.update(report=use["report_nm"].strip(), rcept_no=use["rcept_no"], rcept_dt=use["rcept_dt"], kind=kind)
    b = api("document.xml", rcept_no=use["rcept_no"])
    try:
        zz = zipfile.ZipFile(io.BytesIO(b))
    except Exception:
        c["err"] = "doc"
        return c
    t = ""
    for nm in zz.namelist():
        raw = zz.read(nm)
        for enc in ("utf-8", "euc-kr", "cp949"):
            try:
                t += text_of(raw.decode(enc)) + "\n"
                break
            except UnicodeDecodeError:
                continue
    sec = pick_section(t, kind)
    c["overview"] = re.sub(r"\s+", " ", sec)[:900]
    if kind == "aud":
        c["rev_eok"] = revenue(t)
    hits = []
    for lab, rx in INB:
        for m in re.finditer(rx, t, re.I):
            sn = re.sub(r"\s+", " ", t[max(0, m.start() - 70):m.end() + 70])
            hits.append({"k": lab, "s": sn})
            if sum(1 for h in hits if h["k"] == lab) >= 2:
                break
    c["inb"] = hits
    return c


with ThreadPoolExecutor(5) as ex:
    corps = list(ex.map(detail, corps))
json.dump(corps, open(f"{OUT}/travel.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print("완료", len(corps), "보고서있음", sum(1 for c in corps if c.get("rcept_no")), "인바운드언급", sum(1 for c in corps if c.get("inb")))
