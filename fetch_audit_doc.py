"""임시: 특정 회사의 감사보고서 원문을 공개자료에서 받아 텍스트로 정리 (회사명은 실행 입력으로만 받음)"""
import io, json, os, re, sys, zipfile
import requests

KEY = os.environ["DART_API_KEY"]
NAME = os.environ.get("CORP", "").strip()
B = "https://opendart.fss.or.kr/api/"
os.makedirs("audit_out", exist_ok=True)


def text_of(html):
    s = re.sub(r"(?is)<(script|style).*?</\1>", "", html)
    s = re.sub(r"(?i)</(tr|p|title|h\d|li|div)>|<br\s*/?>", "\n", s)
    s = re.sub(r"(?i)</t[dh]>", "\t", s)
    s = re.sub(r"<[^>]+>", "", s)
    for a, b in (("&nbsp;", " "), ("&amp;", "&"), ("&lt;", "<"), ("&gt;", ">"), ("&cr;", "\n")):
        s = s.replace(a, b)
    s = re.sub(r"[ 　]+", " ", s)
    s = re.sub(r"\n\s*\n+", "\n", s)
    return s


z = zipfile.ZipFile(io.BytesIO(requests.get(B + "corpCode.xml", params={"crtfc_key": KEY}, timeout=120).content))
xml = z.read(z.namelist()[0]).decode("utf-8")
cands = []
for m in re.finditer(r"<list>(.*?)</list>", xml, re.S):
    g = dict(re.findall(r"<(\w+)>(.*?)</\1>", m.group(1)))
    if NAME and NAME in g.get("corp_name", ""):
        cands.append(g)
log = {"name": NAME, "cands": cands, "reports": []}
for c in cands[:5]:
    reps = []
    for page in (1, 2):
        j = requests.get(B + "list.json", params={"crtfc_key": KEY, "corp_code": c["corp_code"], "bgn_de": "20150101",
                                                  "page_no": page, "page_count": 100}, timeout=60).json()
        reps += j.get("list") or []
        if page >= int(j.get("total_page") or 1):
            break
    c["n_reports"] = len(reps)
    log["reports"] += [{"corp": c["corp_name"], "corp_code": c["corp_code"], "rcept_no": r["rcept_no"], "rcept_dt": r["rcept_dt"],
                        "report_nm": r["report_nm"], "flr": r.get("flr_nm")} for r in reps]
KIND = os.environ.get("KIND", "").strip() or "감사보고서"
aud = [r for r in log["reports"] if re.search(KIND, r["report_nm"])]
aud.sort(key=lambda r: r["rcept_dt"], reverse=True)
for r in aud[:int(os.environ.get("TOPN", "4"))]:
    try:
        b = requests.get(B + "document.xml", params={"crtfc_key": KEY, "rcept_no": r["rcept_no"]}, timeout=120).content
        zz = zipfile.ZipFile(io.BytesIO(b))
        out = []
        for nm in zz.namelist():
            raw = zz.read(nm)
            for enc in ("utf-8", "euc-kr", "cp949"):
                try:
                    t = raw.decode(enc); break
                except UnicodeDecodeError:
                    continue
            out.append(f"===== {nm} =====\n" + text_of(t))
        open(f"audit_out/{r['rcept_no']}.txt", "w", encoding="utf-8").write("\n".join(out))
        r["ok"] = True
    except Exception as ex:
        r["err"] = repr(ex)[:200]
json.dump(log, open("audit_out/index.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print("후보", len(cands), "보고서", len(log["reports"]), "감사보고서", len(aud))
