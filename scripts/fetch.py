"""압구정동 아파트 매매 신고를 국토부 API에서 받아 data.json에 누적한다.
- 새로 보이는 거래는 'seen'(감지 시각)을 기록한다.
- 이미 있던 거래가 해제되면 cancelled=True로 바꾼다.
- 첫 실행(기준선)에서 받은 거래는 seen=None (신규 알림에서 제외).
"""
import os, sys, json, time, datetime as dt
import urllib.request, urllib.parse
import xml.etree.ElementTree as ET

KEY = os.environ["DATA_GO_KR_KEY"]
BASE = "https://apis.data.go.kr/1613000/RTMSDataSvcAptTradeDev/getRTMSDataSvcAptTradeDev"
LAWD, DONG = "11680", "압구정동"          # 강남구 / 압구정동
KST = dt.timezone(dt.timedelta(hours=9))
now = dt.datetime.now(KST)

def months(n=4):
    y, m = now.year, now.month
    for _ in range(n):
        yield f"{y}{m:02d}"
        m -= 1
        if m == 0:
            y, m = y - 1, 12

def call(ymd, page):
    q = urllib.parse.urlencode({"LAWD_CD": LAWD, "DEAL_YMD": ymd, "pageNo": page, "numOfRows": 1000})
    url = f"{BASE}?serviceKey={KEY}&{q}"      # 키는 인코딩된 채로 사용
    for i in range(3):
        try:
            with urllib.request.urlopen(url, timeout=30) as r:
                return ET.fromstring(r.read())
        except Exception as e:
            if i == 2: raise
            time.sleep(5)

def rows(ymd):
    page = 1
    while True:
        root = call(ymd, page)
        code = (root.findtext(".//resultCode") or "").strip()
        if code not in ("00", "000"):
            raise SystemExit(f"API 오류 {code}: {root.findtext('.//resultMsg')}")
        items = root.findall(".//item")
        for it in items:
            yield {c.tag: (c.text or "").strip() for c in it}
        total = int(root.findtext(".//totalCount") or 0)
        if page * 1000 >= total or not items:
            break
        page += 1

try:
    db = json.load(open("data.json", encoding="utf-8"))
except Exception:
    db = {"updated": None, "runs": [], "trades": [], "permits": []}

baseline = len(db["trades"]) == 0
by_id = {t["id"]: t for t in db["trades"]}
new = cancel = 0
stamp = now.strftime("%Y-%m-%dT%H:%M:%S+09:00")

for ymd in months():
    seen_ids = {}
    for r in rows(ymd):
        if r.get("umdNm") != DONG:
            continue
        amount = int(r["dealAmount"].replace(",", ""))
        date = f"{r['dealYear']}-{int(r['dealMonth']):02d}-{int(r['dealDay']):02d}"
        base = f"{r['aptNm']}|{r['floor']}|{r['excluUseAr']}|{amount}|{date}"
        n = seen_ids.get(base, 0); seen_ids[base] = n + 1
        tid = f"{base}|{n}"
        cancelled = r.get("cdealType", "").upper() == "O"
        t = by_id.get(tid)
        if t is None:
            t = {"id": tid, "apt": r["aptNm"], "dong": r.get("aptDong", ""), "floor": r["floor"],
                 "area": r["excluUseAr"], "amount": amount, "date": date,
                 "gbn": r.get("dealingGbn", ""), "agent": r.get("estateAgentSggNm", ""),
                 "seen": None if baseline else stamp, "cancelled": cancelled,
                 "cdate": r.get("cdealDay", "")}
            by_id[tid] = t
            if not baseline:
                new += 1
                if cancelled: cancel += 1
        else:
            if r.get("aptDong") and not t["dong"]:
                t["dong"] = r["aptDong"]          # 등기 후 동 정보 추가
            if cancelled and not t["cancelled"]:
                t["cancelled"] = True
                t["cdate"] = r.get("cdealDay", "")
                t["cancel_seen"] = stamp
                cancel += 1

db["trades"] = sorted(by_id.values(), key=lambda t: t["date"], reverse=True)
db["updated"] = stamp
db["runs"] = ([{"at": stamp, "new": new, "cancel": cancel, "baseline": baseline}] + db["runs"])[:60]
json.dump(db, open("data.json", "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
print(f"완료: 신규 {new}건, 해제 {cancel}건, 누적 {len(db['trades'])}건 (기준선={baseline})")
