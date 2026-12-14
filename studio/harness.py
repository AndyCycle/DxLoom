"""Independent, read-only diagnostic candidate harness. Python 3.10+."""

from pathlib import Path
import json, re, hashlib, sys, urllib.request, urllib.parse
from functools import lru_cache
import engine
from common import normalize, load, P


def norm(t):
    return normalize(t).casefold()


def grams(t):
    return set(zip(t, t[1:]))


class Catalog:
    def __init__(self):
        path = P / "catalog.json"
        data = load(path if path.exists() else P / "starter.json")
        self.snapshot = data["snapshot"]
        self.mapping = data.get("mapping", {})
        self.data = {k: data[k] for k in ("cn", "mms")}
        self.proof = load(P / "proof.json") if (P / "proof.json").exists() else {}
        self.uris = data.get("uris", {})
        self.entries = []
        self.index = {}
        for sysname, m in self.data.items():
            for c, t in m.items():
                n = norm(t)
                code = c.casefold()
                i = len(self.entries)
                self.entries.append((sysname, c, t, n, code))
                for g in grams(n) | grams(code):
                    self.index.setdefault(g, set()).add(i)

    @lru_cache(1024)
    def find(self, text, limit=6):
        q = norm(text)
        if not q:
            return []
        out = []
        g = grams(q)
        pool = (
            set().union(*(self.index.get(k, ()) for k in g))
            if g
            else range(len(self.entries))
        )
        for system in self.data:
            hits = []
            for i in pool:
                s, c, t, n, code = self.entries[i]
                if s != system:
                    continue
                if q in (code, n):
                    rank = 0
                elif code.startswith(q) or q in n:
                    rank = 1
                elif len(n) >= 3 and n in q:
                    rank = 2
                elif len(q) >= 3 and len(g & grams(n)) >= max(1, len(g) // 3):
                    rank = 4
                else:
                    continue
                hits.append((rank, -len(grams(n) & g), len(n), c, t))
            for rank, _, _, c, t in sorted(hits)[:limit]:
                v = dict(system=system, code=c, title=t, exact=rank == 0)
                if system == "cn" and c in self.mapping:
                    v["mapped_to"] = self.mapping[c]
                if system == "mms" and c in self.uris:
                    v["uri"] = self.uris[c]
                out.append(v)
        return out

    def verify(self, c):
        if c in self.proof:
            return self.proof[c]
        if any(p not in self.data["mms"] for p in re.split("[&/]", c)):
            raise ValueError("非叶码或目录未收录 " + c)
        route = (
            "http://127.0.0.1:8382/icd/release/11/2025-01/mms/codeinfo/"
            + urllib.parse.quote(c, safe="&.")
        )
        req = urllib.request.Request(
            route,
            headers={
                "API-Version": "v2",
                "Accept-Language": "en",
                "Accept": "application/json",
            },
        )
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(
            req, timeout=5
        ) as f:
            res = json.load(f)
        if res.get("code") != c:
            raise ValueError("WHO解析不一致")
        return dict(code=c, axes=["需补核组配轴"])


DEFAULT_RULES = (
    P / "rules.json" if (P / "rules.json").exists() else P / "pregnancy.json"
)


class Harness:
    def __init__(self, path=DEFAULT_RULES, catalog=None, stages=()):
        self.catalog = catalog or Catalog()
        self.stages = stages
        raw = Path(path).read_bytes() if path else b"{}"

        def unique(items):
            result = {}
            for k, v in items:
                if k in result:
                    raise ValueError("重复键 " + k)
                result[k] = v
            return result

        db = json.loads(raw, object_pairs_hook=unique)
        if path and (
            not db.get("rules")
            or db.get("mms") != "2025-01"
            or db.get("cn_snapshot") != self.catalog.snapshot
        ):
            raise ValueError("目录版本不匹配")
        self.version = (
            db.get("version", "catalog") + "-" + hashlib.sha256(raw).hexdigest()[:12]
        )
        self.rules = db.get("rules", {})
        self.alias = {}
        for k, v in self.rules.items():
            if (
                v["id"] != k
                or not isinstance(v["terms"], list)
                or not v["terms"]
                or not v["note"]
                or not v["kind"]
                or not v["validation"]
            ):
                raise ValueError(k)
            if any(not isinstance(v[f], str) for f in ("cn_title", "mms_title")):
                raise ValueError(k)
            c, m = v["cn"], v["mms"]
            if c and self.catalog.data["cn"].get(c) != v["cn_title"]:
                raise ValueError("医保码名冲突 " + k)
            if m:
                proof = self.catalog.verify(m)
                label = " / ".join(
                    self.catalog.data["mms"][p] for p in re.split("[&/]", m)
                )
                if v["mms_title"] != label:
                    raise ValueError("MMS码名冲突 " + k)
                v["axes"] = proof["axes"]
            if k.startswith("PR"):
                continue
            for t in v["terms"]:
                q = norm(t)
                if not q or self.alias.setdefault(q, k) != k:
                    raise ValueError("同词冲突 " + t)
        if self.rules:
            tok = engine.active.set((self.rules, self.alias))
            try:
                for k, v in self.rules.items():
                    if not k.startswith("PR"):
                        for t in v["terms"]:
                            if engine.match(t) != k:
                                raise ValueError("模式冲突 " + t)
            finally:
                engine.active.reset(tok)

    def search(self, q, limit=25):
        t = norm(q)
        hits = []
        for k, v in self.rules.items():
            fields = [
                k,
                *v["terms"],
                v["cn"] or "",
                v["mms"] or "",
                v["cn_title"],
                v["mms_title"],
            ]
            rank = min(
                (0 if t == norm(s) else 1 for s in fields if t in norm(s)), default=2
            )
            if rank < 2:
                hits.append((rank, k))
        return dict(
            version=self.version,
            total=len(hits),
            rules=[self.rules[k] for _, k in sorted(hits)[:limit]],
            catalog=self.catalog.find(q),
        )

    def run(self, x, model=None, lookup=True):
        q = x["text"]
        t = norm(q)
        if not t or len(q) > 180:
            raise ValueError("请输入单项诊断")
        profile = x.get("profile", "maternal")
        if profile not in ("maternal", "general", "newborn"):
            raise ValueError("未知场景")
        out = dict(
            id=x.get("id"),
            version=self.version,
            status="review",
            candidates=[],
            proxy=None,
            lookup=[],
            suggested=[],
            writeback=False,
            trace=[],
        )
        if (
            x.get("assertion") != "affirmed"
            or x.get("time") != "current"
            or x.get("subject") != profile
            or re.search(
                "否认|没有|未见|排除|待排|疑似|家族史|既往|[?？]|^无(?!需药物|症状|痛|脑)",
                t,
            )
        ):
            return dict(out, status="blocked", reason="主体、断言或时态不满足")
        for stage in self.stages:
            reason = stage(x)
            if reason:
                return dict(out, status="blocked", reason=reason)
        if profile == "maternal" and re.search(
            "^新生儿|^早产儿|低出生体重儿|^足月儿", t
        ):
            return dict(out, status="blocked", reason="母婴主体冲突")
        if profile == "maternal" and self.rules:
            ctx = x.get("context", [])
            if not isinstance(ctx, list) or not all(isinstance(v, str) for v in ctx):
                raise ValueError("context 应为字符串数组")
            if x.get("onset") not in (None, "", "自然临产", "非自然临产", "引产"):
                raise ValueError("临产方式无效")
            tok = engine.active.set((self.rules, self.alias))
            try:
                d = engine.query(dict(x, id=x.get("id")))
            finally:
                engine.active.reset(tok)
            out.update(
                reason=d["basis"], candidates=d["semantic"], proxy=d["research_proxy"]
            )
            out["trace"].append("maternal")
            if (
                d["ids"]
                or d["proxy"]
                or d["basis"] not in ("待独立复核", "限定或多义待核")
            ):
                out["status"] = "conditional" if d["ids"] else "review"
                for v in d["semantic"]:
                    if (
                        v.get("axes")
                        or v.get("prior_review") != "认可"
                        or v["kind"] != "条件对应"
                        or not v["mms"]
                        or not v["cn"]
                        or x["field"] != "产科合并症"
                        or norm(q) in {norm(t) for t in v.get("added_terms", [])}
                    ):
                        out["status"] = "review"
                return out
        if not lookup:
            return dict(out, reason="无规则")
        return self.retrieve(x, out, model)

    def retrieve(self, x, out, model=None):
        q = x["text"]
        profile = x.get("profile", "maternal")
        hits = self.catalog.find(q)
        if profile == "maternal":
            hits = [
                v
                for v in hits
                if not (
                    v["system"] == "cn"
                    and v["code"].startswith("P")
                    or v["system"] == "mms"
                    and v["code"].startswith("K")
                )
            ]
        if profile == "newborn":
            hits = [
                v
                for v in hits
                if not (
                    v["system"] == "cn"
                    and v["code"].startswith("O")
                    or v["system"] == "mms"
                    and v["code"].startswith(("JA", "JB"))
                )
            ]
        out.update(lookup=hits, reason="仅目录检索，须核主体和语义")
        out["trace"].append("catalog")
        return self.rank(x, out, model) if model or x.get("allow_remote") else out

    def rank(self, x, out, model):
        q = x["text"]
        hits = out["lookup"]
        if (
            model
            and hits
            and x.get("allow_remote") is True
            and not re.search(r"\d{6}|身份证|电话|姓名|住址|病案号|@", q)
        ):
            try:
                nums = model(
                    q, [[i, h["system"], h["title"]] for i, h in enumerate(hits, 1)]
                )
                if (
                    type(nums) != list
                    or len(nums) > 2
                    or any(type(i) != int or not 1 <= i <= len(hits) for i in nums)
                ):
                    raise ValueError()
                selected = [hits[i - 1] for i in nums]
                if len({h["system"] for h in selected}) != len(nums):
                    raise ValueError()
                for item in selected:
                    if not item["exact"] and any(
                        h["exact"] and h["system"] == item["system"] for h in hits
                    ):
                        raise ValueError()
                out["suggested"] = selected
                out["trace"].append("ranked" if nums else "abstained")
            except Exception as e:
                out["trace"].append("model_rejected:" + type(e).__name__)
        if x.get("allow_remote") is True and not model:
            out["trace"].append("model_not_configured")
        return out


def case(text, **kw):
    return dict(
        dict(
            text=text,
            profile="maternal",
            subject="maternal",
            assertion="affirmed",
            time="current",
            field="产科合并症",
        ),
        **kw,
    )


if __name__ == "__main__":
    import argparse

    p = argparse.ArgumentParser()
    p.add_argument("--catalog-only", action="store_true")
    p.add_argument("--rules", default=DEFAULT_RULES)
    p.add_argument("--search")
    p.add_argument("--model")
    a = p.parse_args()
    h = Harness(None if a.catalog_only else a.rules)
    model = None
    if a.model:
        from ark import Ark

        model = Ark(a.model)
    sys.stdout.reconfigure(encoding="utf8")
    if a.search:
        print(json.dumps(h.search(a.search), ensure_ascii=False))
    else:
        sys.stdin.reconfigure(encoding="utf-8-sig")
        for line in sys.stdin:
            try:
                print(
                    json.dumps(h.run(json.loads(line), model), ensure_ascii=False),
                    flush=True,
                )
            except (KeyError, ValueError, TypeError, AttributeError) as e:
                print(
                    json.dumps(dict(status="invalid", error=type(e).__name__)),
                    flush=True,
                )
