"""Check The Orchard e-Reservation Monitoring page for Palmer tee times and push to ntfy.

Env vars:
  NTFY_TOPIC   ntfy.sh topic to publish to (required to send alerts)
  WATCH_DATE   yyyy-mm-dd (default 2026-12-22)
  WATCH_TIMES  comma-separated times as shown on the site
  STATE_FILE   where the last-notified set is stored (default state/last.txt)
"""
import datetime as dt
import html
import http.cookiejar
import os
import re
import sys
import urllib.parse
import urllib.request

URL = "https://theorchardgolf.club:9092/"
DATE = os.environ.get("WATCH_DATE", "2026-12-22")
TIMES = [t.strip() for t in os.environ.get(
    "WATCH_TIMES",
    "10:51 AM,11:27 AM,12:21 PM,12:30 PM,12:39 PM,12:48 PM,12:57 PM,01:06 PM,01:15 PM,01:24 PM",
).split(",")]
TOPIC = os.environ.get("NTFY_TOPIC", "")
STATE_FILE = os.environ.get("STATE_FILE", "state/last.txt")
MANILA = dt.timezone(dt.timedelta(hours=8))


def parse_time(t: str) -> dt.datetime:
    d = dt.date.fromisoformat(DATE)
    return dt.datetime.combine(d, dt.datetime.strptime(t, "%I:%M %p").time(), MANILA)


def cells(row_html: str) -> list[str]:
    out = []
    for m in re.finditer(r"(?s)<t[dh][^>]*>(.*?)</t[dh]>", row_html):
        text = re.sub(r"(?s)<[^>]+>", " ", m.group(1))
        out.append(re.sub(r"\s+", " ", html.unescape(text)).strip())
    return out


def fetch_palmer() -> dict[str, str]:
    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    opener.addheaders = [("User-Agent", "Mozilla/5.0 (tee-time watcher)")]
    first = opener.open(URL, timeout=90).read().decode("utf-8", "replace")
    token = re.search(r'name="_token" value="([^"]+)"', first).group(1)
    body = urllib.parse.urlencode({"_token": token, "startDate": DATE, "display": "block"}).encode()
    page = opener.open(URL, data=body, timeout=120).read().decode("utf-8", "replace")

    rows = re.findall(r"(?s)<tr[^>]*>(.*?)</tr>", page)
    if not rows:
        raise RuntimeError("No table rows returned")
    header = cells(rows[0])
    idx = header.index("Palmer")
    status = {}
    for r in rows[1:]:
        c = cells(r)
        if len(c) > idx:
            status[c[0]] = c[idx]
    return status


def notify(title: str, message: str) -> None:
    if not TOPIC:
        print("NTFY_TOPIC not set; skipping push")
        return
    req = urllib.request.Request(
        f"https://ntfy.sh/{TOPIC}",
        data=message.encode(),
        headers={"Title": title, "Priority": "urgent", "Tags": "golf", "Click": URL},
    )
    urllib.request.urlopen(req, timeout=30)


def main() -> int:
    now = dt.datetime.now(MANILA)
    pending = [t for t in TIMES if parse_time(t) > now]
    if "--test" in sys.argv:
        notify("Orchard watcher test", f"Phone alerts work. Watching Palmer on {DATE}.")
        print("Test notification sent")
        return 0
    if not pending:
        print(f"All watched times on {DATE} have passed; nothing to do.")
        return 0

    status = fetch_palmer()
    summary = ", ".join(f"{t}={status.get(t, 'n/a')}" for t in pending)
    print(f"{now:%Y-%m-%d %H:%M} PHT  {DATE}  {summary}")

    available = [t for t in pending if status.get(t) == "Available"]
    last = ""
    if os.path.exists(STATE_FILE):
        last = open(STATE_FILE, encoding="utf-8").read().strip()
    current = ",".join(available)

    # Push only when the set of open slots changes (so you are not pinged every 5 minutes).
    if available and current != last:
        notify("Palmer slot OPEN - Orchard", f"{DATE}: " + ", ".join(available) + " available under Palmer. Book now!")
        print("Notified:", current)
    os.makedirs(os.path.dirname(STATE_FILE) or ".", exist_ok=True)
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        f.write(current)
    return 0


if __name__ == "__main__":
    sys.exit(main())
