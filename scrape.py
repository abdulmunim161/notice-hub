"""Collects the newest notices from three Bangladesh gov portals into data/notices.json."""
import html as htmllib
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
    {"id": "nu", "name": "National University (NU)", "kind": "nu", "limit": 30,
     "url": "https://www.nu.ac.bd/recent-news-notice.php"},
]
NU_EXCLUDE_PRESS = True   # set to False to also list NU news/press releases
NU_VERIFY_SSL = True      # if the NU run fails with an SSL error, tell me before changing this
OUT = Path(__file__).parent / "data" / "notices.json"
KEEP = 600
BN = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")
DATE_RE = re.compile(r"(\d{2})-(\d{2})-(\d{4})")
HEADERS = {"User-Agent": "Mozilla/5.0 (personal notice aggregator)"}
MONTHS = {"jan":1,"feb":2,"mar":3,"apr":4,"may":5,"jun":6,"jul":7,"aug":8,"sep":9,"oct":10,"nov":11,"dec":12,
          "জানুয়ারি":1,"জানুয়ারী":1,"ফেব্রুয়ারি":2,"ফেব্রুয়ারী":2,"মার্চ":3,"এপ্রিল":4,"মে":5,"জুন":6,
          "জুলাই":7,"আগস্ট":8,"সেপ্টেম্বর":9,"অক্টোবর":10,"নভেম্বর":11,"ডিসেম্বর":12}


def iso_date(raw):
    """07-12-2026 / 7/12/2026 / 2026-12-07 / '7 December 2026' / 'Dec 7, 2026' -> 2026-12-07; '' if unknown."""
    t = (raw or "").translate(BN)
    try:
        m = re.search(r"(\d{1,2})\s*[-/.]\s*(\d{1,2})\s*[-/.]\s*(\d{4})", t)
        if m:
            d, mo, y = map(int, m.groups())
            return datetime(y, mo, d).strftime("%Y-%m-%d")
        m = re.search(r"(\d{4})\s*[-/.]\s*(\d{1,2})\s*[-/.]\s*(\d{1,2})", t)
        if m:
            y, mo, d = map(int, m.groups())
            return datetime(y, mo, d).strftime("%Y-%m-%d")
        m = re.search(r"(\d{1,2})\s+([^\s\d,.\-/]+)[,\s]+(\d{4})", t)
        if m:
            d, name, y = int(m.group(1)), m.group(2).lower(), int(m.group(3))
            mo = MONTHS.get(name) or MONTHS.get(name[:3])
            if mo:
                return datetime(y, mo, d).strftime("%Y-%m-%d")
        m = re.search(r"([^\s\d,.\-/]+)\s+(\d{1,2})[,\s]+(\d{4})", t)
        if m:
            name, d, y = m.group(1).lower(), int(m.group(2)), int(m.group(3))
            mo = MONTHS.get(name) or MONTHS.get(name[:3])
            if mo:
                return datetime(y, mo, d).strftime("%Y-%m-%d")
    except ValueError:
        pass
    return ""

NU_ROW_RE = re.compile(r'<div class="news-item"><a[^>]*?href="([^"]+)"[^>]*>(.*?)</a>', re.S)
NU_DATE_RE = re.compile(r'<b class="dated-document">\s*(.*?)\s*</b>', re.S)


def clean(s):
    return re.sub(r"\s+", " ", s or "").strip()


def get_html(url, limit=None, verify=True):
    last = None
    for attempt in range(3):
        try:
            r = requests.get(url, headers=HEADERS, timeout=45, verify=verify, stream=bool(limit))
            r.raise_for_status()
            if limit:  # big page: read only the top part, where the newest rows are
                buf = b""
                for chunk in r.iter_content(65536):
                    buf += chunk
                    if len(buf) >= limit:
                        break
                r.close()
                return buf.decode("utf-8", errors="ignore")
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


def parse_nu(html, base, src_id, top_n=30):
    items = []
    for row in html.split("<tr>")[1:]:
        m = NU_ROW_RE.search(row)
        if not m:
            continue
        href = urljoin(base, htmllib.unescape(m.group(1)).strip()).replace(" ", "%20")
        title = re.sub(r"<[^>]+>", "", m.group(2))
        title = clean(htmllib.unescape(title))
        d = NU_DATE_RE.search(row)
        raw = clean(d.group(1)) if d else ""
        press = title.startswith("সংবাদ বিজ্ঞপ্তি") or "press_release" in href.lower()
        if NU_EXCLUDE_PRESS and press:
            continue
        # the title link itself opens the notice PDF, so there is no separate detail page
        items.append({"source": src_id, "title": title, "issue": "", "branch": "",
                      "date": iso_date(raw), "url": href, "files": []})
        if len(items) >= top_n:
            break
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
            if s.get("kind") == "nu":
                items = parse_nu(get_html(s["url"], limit=600_000, verify=NU_VERIFY_SSL), s["url"], s["id"], s.get("limit", 30))
            else:
                items = parse(get_html(s["url"]), s["url"], s["id"])
            if len(items) < 3:
                raise RuntimeError(f"only {len(items)} rows parsed (layout changed?)")
            for it in items:
                prev = notices.get(it["url"])
                it["first_seen"] = prev["first_seen"] if prev else now
                if not it["date"]:  # date could not be read: keep the old one, else use the day first seen
                    it["date"] = (prev or {}).get("date") or now[:10]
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
