"""Read the public ICD-10 page and its chapter list. Stage only, never overwrite a live release."""

import datetime, hashlib, json, re, time
from html.parser import HTMLParser
from pathlib import Path
import requests

PAGE = "https://code.nhsa.gov.cn/search.html?sysflag=80"
ROOT = "https://code.nhsa.gov.cn/jbzd/public/"


class Pairs(HTMLParser):
    def __init__(self):
        super().__init__()
        self.entries = {}
        self.code = None
        self.text = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "a":
            self.code = a.get("name") if "code" in a.get("class", "").split() else None
        if tag == "span" and self.code:
            self.text = ""

    def handle_data(self, d):
        if self.text is not None:
            self.text += d

    def handle_endtag(self, tag):
        if tag == "span" and self.text is not None:
            t = self.text.strip()
            if t and self.entries.setdefault(self.code, t) != t:
                raise ValueError(self.code)
            self.code = None
            self.text = None


def sync():
    dest = Path("nhsa-stage")
    dest.mkdir(exist_ok=True)
    s = requests.Session()
    s.headers.update({"User-Agent": "Mozilla/5.0"})

    def fetch(url, data=None):
        r = s.request("GET" if data is None else "POST", url, data=data, timeout=50)
        r.raise_for_status()
        return r

    page = fetch(PAGE).content.decode("utf8")
    if "/jbzd/public/dataWesterSearch.html" not in page:
        raise ValueError("ICD-10 page not found")
    pdf = re.search(
        r"dataWesterSearch.html',1,'(https://code.nhsa.gov.cn/file/[^']+)','([a-f0-9]{32})'",
        page,
    )
    if not pdf:
        raise ValueError("PDF checksum unavailable")
    doc = dest / "official.pdf"
    if not doc.exists() or hashlib.md5(doc.read_bytes()).hexdigest() != pdf[2]:
        doc.write_bytes(fetch(pdf[1]).content)
    if hashlib.md5(doc.read_bytes()).hexdigest() != pdf[2]:
        raise ValueError("PDF MD5 mismatch")
    s.headers.update({"Referer": PAGE})
    ref = fetch(ROOT + "dataWesterSearch.html?batchNumber=")
    s.headers.update({"Referer": ref.url})
    tree = fetch(ROOT + "toStdIcdTreeList.html", {"icdName": ""}).json()
    nodes = {int(v["partnum"]): v for v in tree if str(v["icdPid"]) == "0"}
    print(
        [(i, v["icdCode"], v["icdName"]) for i, v in nodes.items() if i >= 21],
        flush=True,
    )
    if not set(range(1, 23)) <= set(nodes):
        raise ValueError(list(nodes))
    catalog = {}
    meta = dict(
        source=PAGE, pdf_md5=pdf[2], chapters=[], date=str(datetime.date.today())
    )
    for i, node in sorted(nodes.items()):
        time.sleep(0.6)
        response = fetch(
            ROOT + "toStdIcdDetail.html",
            {"icdId": json.dumps([node["icdId"]]), "params": ""},
        )
        raw = response.content
        (dest / f"{i}.html").write_bytes(raw)
        parser = Pairs()
        parser.feed(raw.decode("utf-8-sig"))
        if not parser.entries and i <= 22:
            raise ValueError(i)
        for code, name in parser.entries.items():
            if catalog.setdefault(code, name) != name:
                raise ValueError(code)
        meta["chapters"].append(
            dict(
                chapter=i,
                title=node["icdName"],
                date=response.headers.get("Date"),
                count=len(parser.entries),
                sha256=hashlib.sha256(raw).hexdigest(),
            )
        )
        print(i, len(parser.entries), flush=True)
    for k, v in [("catalog", catalog), ("source", meta)]:
        (dest / (k + ".json")).write_text(
            json.dumps(v, ensure_ascii=False, indent=1), encoding="utf8"
        )


if __name__ == "__main__":
    sync()
