"""Collects the newest notices from three Bangladesh gov portals into data/notices.json."""
import json, re, sys, time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

SOURCES = [
    {"id": "shed", "name": "Secondary & Higher Education Division (SHED)",
     "url": "https://shed.gov.bd/pages/moedu-office-orders?filters=%7B%22category%22%3A%20%22691995ee933eb65569ddc1bf%22%7D"},
    {"id": "dshe", "name": "DSHE (Directorate)",
     "url": "https://dshe.gov.bd/pages/moedu-office-orders?filters=%7B%22category%22%3A%20%22691995ee933eb65569ddc1bf%22%7D"},
    {"id": "rajboard", "name": "Rajshahi Education Board",
     "url": "https://rajshahieducationboard.gov.bd/pages/notices"},
]
OUT = Path(__file__).parent / "data" / "notices.json"
KEEP = 600
BN = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")
DATE_RE = re.compile(r"(\d{2})-(\d{2})-(\d{4})")
HEADERS = {"User-Agent": "Mozilla/5.0 (personal notice aggregator)"}


def clean(s):
    return re.sub(r"\s+", " ", s or "").strip()


def get_html(url):
    last = None
    for attempt in range(3):
        try:
            r = requests.get(url, headers=HEADERS, timeout=45)
            r.raise_for_status()
            r.encoding = "utf-8"
            return r.text
        except Exception as e:
            last = e
            time.sleep(4 * (attempt + 1))
    raise last


def parse(html, base, src_id):
    soup = BeautifulSoup(html, "html.parser")
    items = []
    for tr in soup.find_all("tr"):
        tds = tr.find_all("td")
        if len(tds) < 5:
            continue
        m = DATE_RE.search(clean(tr.get_text(" ")).translate(BN))
        if not m:
            continue
        d, mo, y = m.groups()
        links = [urljoin(base, a["href"].strip()) for a in tr.find_all("a", href=True)]
        if not links:
            continue
        detail, files = links[-1], links[:-1]
        issue = branch = ""
        if len(tds) >= 8:  # ministry/directorate layout has issue-number and branch columns
            issue, branch = clean(tds[2].get_text()), clean(tds[3].get_text())
        title = clean(tds[1].get_text())
        if not title:
            continue
        items.append({"source": src_id, "title": title, "issue": issue, "branch": branch,
                      "date": f"{y}-{mo}-{d}", "url": detail, "files": files})
    return items


def main():
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    old = {}
    if OUT.exists():
        try:
            old = json.loads(OUT.read_text(encoding="utf-8"))
        except Exception:
            old = {}
    notices = {n["url"]: n for n in old.get("notices", [])}
    status = old.get("sources", {})
    for s in SOURCES:
        st = status.get(s["id"], {})
        st["name"] = s["name"]
        st["page"] = s["url"]
        try:
            items = parse(get_html(s["url"]), s["url"], s["id"])
            if len(items) < 3:
                raise RuntimeError(f"only {len(items)} rows parsed (layout changed?)")
            for it in items:
                prev = notices.get(it["url"])
                it["first_seen"] = prev["first_seen"] if prev else now
                notices[it["url"]] = it
            st.update(ok=True, last_ok=now, error="", rows=len(items))
        except Exception as e:
            st.update(ok=False, error=f"{type(e).__name__}: {str(e)[:200]}")
            print(f"[{s['id']}] FAILED: {e}", file=sys.stderr)
        status[s["id"]] = st
    ordered = sorted(notices.values(), key=lambda n: (n["date"], n["first_seen"]), reverse=True)[:KEEP]
    data = {"updated": now, "sources": status, "notices": ordered}
    OUT.parent.mkdir(exist_ok=True)
    new_text = json.dumps(data, ensure_ascii=False, indent=1)
    # avoid a commit every hour when nothing changed except the timestamp
    if OUT.exists():
        prev = json.loads(OUT.read_text(encoding="utf-8"))
        if prev.get("notices") == ordered and prev.get("sources") == status:
            return
    OUT.write_text(new_text, encoding="utf-8")


if __name__ == "__main__":
    main()
