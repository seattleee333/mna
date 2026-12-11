"""임시: 공공데이터포털 '중국 단체관광객 유치 전담여행사 명단' 파일 받기"""
import os, re, json, requests
os.makedirs("travel_out", exist_ok=True)
S = requests.Session(); S.headers["User-Agent"] = "Mozilla/5.0"
log = {}
pg = S.get("https://www.data.go.kr/data/15096067/fileData.do", timeout=60).text
open("travel_out/page.html", "w").write(pg)
log["ids"] = sorted(set(re.findall(r"FILE_\d{10,}", pg)))
try:
    j = S.get("https://www.data.go.kr/tcs/dss/selectFileDataDownload.do", params={"publicDataPk": "15096067", "fileDetailSn": "1"}, timeout=60)
    log["sel"] = j.text[:2000]
    m = re.search(r'"atchFileId"\s*:\s*"([^"]+)"', j.text)
    if m:
        log["ids"].insert(0, m.group(1))
except Exception as e:
    log["selerr"] = repr(e)
for fid in log["ids"][:5]:
    for sn in ("1", "0"):
        r = S.get("https://www.data.go.kr/cmm/cmm/fileDownload.do", params={"atchFileId": fid, "fileDetailSn": sn, "dataNm": "x"}, timeout=60)
        log.setdefault("tries", []).append([fid, sn, r.status_code, r.headers.get("content-type"), len(r.content)])
        if r.status_code == 200 and len(r.content) > 2000 and b"<html" not in r.content[:500].lower():
            open("travel_out/cn_agency.xlsx", "wb").write(r.content)
            log["ok"] = [fid, sn]
            break
    if "ok" in log:
        break
json.dump(log, open("travel_out/cn_log.json", "w"), ensure_ascii=False, indent=1)
print(json.dumps(log, ensure_ascii=False)[:1500])
