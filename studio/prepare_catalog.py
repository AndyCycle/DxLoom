"""Install independently obtained official tables locally. Run in the studio directory."""

import argparse, csv, hashlib, io, json, zipfile, urllib.request
from pathlib import Path
from common import P, load

URL = "https://icdcdn.who.int/static/releasefiles/2025-01/SimpleTabulation-ICD-11-MMS-zh.zip"
DIGEST = "bfd24affe9c5f4920ccac6c2c7cf19e08973d97ae3e767d3fe136ef3a52db00f"


def who(raw):
    if hashlib.sha256(raw).hexdigest() != DIGEST:
        raise ValueError("WHO 文件哈希变化，暂停更新")
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        txt = z.read("SimpleTabulation-ICD-11-MMS-zh.txt").decode("utf-8-sig")
    rows = csv.DictReader(io.StringIO(txt), delimiter="\t")
    names = {}
    uris = {}
    for v in rows:
        k = v["Code"]
        if k and v["isLeaf"] == "True" and not k.startswith("X"):
            names[k] = v["Title"].lstrip("- ").strip()
            uris[k] = v["Linearization URI"]
    if len(names) != 16019:
        raise ValueError("WHO 目录条目数不符")
    return names, uris


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--zip", type=Path, help="WHO 2025-01 简表 ZIP 文件")
    ap.add_argument("--nhsa", type=Path, help="nhsa-stage 文件夹，含主目录与附录")
    a = ap.parse_args()
    dest = P / "catalog.json"
    db = load(dest if dest.exists() else P / "starter.json")
    if a.nhsa:
        data = load(a.nhsa / "catalog.json")
        from nhsa_sync import Pairs

        src = load(a.nhsa / "source.json")
        if [v["chapter"] for v in src["chapters"][:22]] != list(range(1, 23)):
            raise ValueError("章节不完整")
        cn = {}
        for v in src["chapters"][:22]:
            content = (a.nhsa / (str(v["chapter"]) + ".html")).read_bytes()
            if hashlib.sha256(content).hexdigest() != v["sha256"]:
                raise ValueError("医保章节校验失败")
            parser = Pairs()
            parser.feed(content.decode("utf-8-sig"))
            cn.update(parser.entries)
        if cn.items() - data.items():
            raise ValueError("医保目录核对失败")
        for c in db["mapping"]:
            if c not in cn:
                cn[c] = db["cn"][c]
        for k, v in db["cn"].items():
            if cn.get(k) != v:
                raise ValueError("旧版本码名冲突 " + k)
        db.update(cn=cn, checked=src["date"])
    raw = (
        a.zip.read_bytes() if a.zip else urllib.request.urlopen(URL, timeout=60).read()
    )
    names, uris = who(raw)
    if db["mms"].items() - names.items():
        raise ValueError("MMS 标题不一致，未覆盖")
    db.update(mms=names, uris=uris)
    tmp = dest.with_suffix(".tmp")
    tmp.write_text(json.dumps(db, ensure_ascii=False), encoding="utf8")
    tmp.replace(dest)
    print("医保", len(db["cn"]), "WHO MMS", len(names))


if __name__ == "__main__":
    main()
