"""Composable, per-record workflow. Stages consume a guarded result, never arbitrary code."""

import json
import time
from copy import deepcopy
from harness import Harness, case, norm

BLOCKS = {
    "filter": ("条件筛选", "按字段保留记录"),
    "maternal": ("妊娠字典", "核对原词与母方背景"),
    "custom": ("自备字典", "从导入的词典精确匹配"),
    "catalog": ("标准目录", "检索医保和 WHO 候选"),
    "model": ("模型选择", "只在目录候选中排序"),
    "review": ("人工复核", "标出缺码或所有候选"),
}
PROFILES = ("maternal", "general", "newborn")
FIELDS = (
    "field",
    "text",
    "delivery",
    "conception",
    "onset",
    "subject",
    "profile",
    "assertion",
    "time",
)


def allowed(profile, system, code):
    if not code:
        return True
    return not (
        (profile == "maternal" and code.startswith("P" if system == "cn" else "K"))
        or (
            profile == "newborn"
            and code.startswith("O" if system == "cn" else ("JA", "JB"))
        )
    )


def dictionary(items, catalog):
    if not isinstance(items, list):
        raise ValueError("自备字典须为 JSON 数组")
    index = {}
    for i, row in enumerate(items, 1):
        if (
            not isinstance(row, dict)
            or not isinstance(row.get("text"), str)
            or not norm(row["text"])
        ):
            raise ValueError(f"第 {i} 条缺少诊断词")
        key = norm(row["text"])
        if key in index:
            raise ValueError(f"第 {i} 条有重复词")
        c, m = row.get("cn"), row.get("mms")
        if not (c or m):
            raise ValueError(f"第 {i} 条未填写编码")
        for system, k in [("cn", c), ("mms", m)]:
            if k is not None and (
                not isinstance(k, str) or (k and k not in catalog.data[system])
            ):
                raise ValueError(
                    f"第 {i} 条 {system} 未在当前目录命中，请核对或导入完整目录"
                )
        index[key] = dict(
            id=f"USER-{i}",
            terms=[row["text"]],
            cn=c,
            mms=m,
            cn_title=catalog.data["cn"].get(c, ""),
            mms_title=catalog.data["mms"].get(m, ""),
            note=str(row.get("note", "用户词典，核实适用范围与组配条件")),
            kind="自备字典",
        )
    return index


class Flow:
    def __init__(self, config, h, free=None, model=None):
        self.h = h
        self.free = free or Harness(None, h.catalog)
        self.model = model
        self.profile = config.get("profile", "maternal")
        self.steps = config["steps"]
        if (
            self.profile not in PROFILES
            or not isinstance(self.steps, list)
            or not 1 <= len(self.steps) <= 16
        ):
            raise ValueError("请选择场景和 1 至 16 个处理节点")
        kinds = []
        self.custom = {}
        for s in self.steps:
            k = s["type"]
            if k not in BLOCKS or (k in kinds and k != "filter"):
                raise ValueError("节点未知或重复")
            if k == "filter" and (
                "model" in kinds
                or s.get("field") not in FIELDS
                or not isinstance(s.get("value"), str)
                or not s["value"].strip()
                or s.get("op", "contains") not in ("contains", "equals", "exclude")
            ):
                raise ValueError("筛选必须在远程调用前执行，请填写字段与条件")
            if k == "maternal" and self.profile != "maternal":
                raise ValueError("只有母方场景可用妊娠字典")
            if k == "custom":
                self.custom = dictionary(config.get("dictionary", []), h.catalog)
                if not self.custom:
                    raise ValueError("请先导入自备 JSON 词典")
            if k == "model" and "catalog" not in kinds:
                raise ValueError("模型选择需要上游的标准目录")
            if "review" in kinds:
                raise ValueError("请将人工复核放在最后")
            if k in ("maternal", "custom") and "catalog" in kinds:
                raise ValueError("请把优先字典放在标准目录之前")
            if s.get("when", "missing") not in ("missing", "always"):
                raise ValueError("路由条件错误")
            kinds.append(k)
        self.config = config

    def stage(self, s, x, o):
        k = s["type"]
        if o["status"] == "blocked":
            return False
        if k == "filter":
            v = norm(x.get(s["field"]) or "")
            val = norm(s["value"])
            keep = {"contains": val in v, "equals": val == v, "exclude": val not in v}[
                s.get("op", "contains")
            ]
            if not keep:
                o.update(
                    status="blocked",
                    reason="流程筛选未通过",
                    candidates=[],
                    lookup=[],
                    suggested=[],
                    proxy=None,
                )
            return True
        if k == "review":
            if (
                s.get("when") == "always"
                or not o["candidates"]
                or any(not r["cn"] or not r["mms"] for r in o["candidates"])
            ):
                o["status"] = "review"
            return True
        if o.get("locked"):
            return False
        if k == "model":
            if not o["lookup"]:
                return False
            self.free.rank(x, o, self.model)
            if not x.get("allow_remote"):
                o["trace"].append("本次未授权模型调用")
            elif not o["trace"][-1:] or o["trace"][-1] == "catalog":
                o["trace"].append("脱敏检查未通过")
            return True
        missing = {
            sys for sys in ("cn", "mms") if not any(v[sys] for v in o["candidates"])
        }
        if (
            o["candidates"]
            and s.get("when", "missing") == "missing"
            and (not missing or k != "catalog")
        ):
            return False
        if k == "catalog":
            reason = o["reason"]
            self.free.retrieve(dict(x, allow_remote=False), o)
            if s.get("when", "missing") == "missing":
                o["lookup"] = [v for v in o["lookup"] if v["system"] in missing]
            if not o["candidates"]:
                o["status"] = "review"
            if o["candidates"]:
                o["reason"] = reason
            return True
        if k == "maternal":
            d = self.h.run(x, lookup=False)
            if d["reason"] in ("无规则", "待独立复核", "限定或多义待核"):
                return True
            if not d["candidates"]:
                o.update(d, locked=True)
                return True
            hits = d["candidates"]
            o.update(reason=d["reason"], proxy=d["proxy"], status=d["status"])
            if any(
                v["id"] in ("NEW01", "NEW42", "NEW64", "NEW65", "MAP1", "RV9")
                for v in hits
            ):
                o["locked"] = True
        else:
            item = self.custom.get(norm(x["text"]))
            if not item:
                return True
            if any(not allowed(self.profile, sys, item[sys]) for sys in ("cn", "mms")):
                o.update(
                    status="blocked",
                    reason="自备字典主体冲突",
                    candidates=[],
                    proxy=None,
                )
                return True
            hits = [item]
            o.update(reason="自备字典命中", status="review")
        if o["candidates"]:
            o.update(reason="多字典命中，核对差异", status="review")
        o["candidates"] += hits
        return True

    def events(self, records, allow_remote=False):
        if not isinstance(records, list) or not 1 <= len(records) <= 200:
            raise ValueError("每批 1 至 200 条")
        inputs = []
        results = []
        for i, r in enumerate(records):
            x = (
                case(r, subject=self.profile, profile=self.profile)
                if isinstance(r, str)
                else dict(r)
            )
            if not isinstance(x.get("text"), str):
                raise ValueError("每条诊断需要 text 字符串")
            if x.get("profile", self.profile) != self.profile:
                raise ValueError("场景不一致")
            x.update(
                profile=self.profile,
                id=x.get("id", i + 1),
                allow_remote=allow_remote is True,
            )
            x.setdefault("field", "产科合并症")
            o = self.free.run(dict(x, allow_remote=False), lookup=False)
            if o["status"] != "blocked":
                o["reason"] = "等待匹配"
            o["version"] = (
                self.h.version
                if any(s["type"] == "maternal" for s in self.steps)
                else self.free.catalog.snapshot
            )
            inputs.append(x)
            results.append(o)
        yield dict(type="input", version=self.h.version, records=inputs)
        for i, s in enumerate(self.steps):
            start = time.perf_counter()
            yield dict(type="start", index=i)
            ran = 0
            for x, o in zip(inputs, results):
                ran += int(self.stage(s, x, o))
            yield dict(
                type="step",
                index=i,
                kind=s["type"],
                ran=ran,
                ms=round((time.perf_counter() - start) * 1000),
                blocked=sum(o["status"] == "blocked" for o in results),
                hits=sum(bool(o["candidates"] or o["suggested"]) for o in results),
                records=deepcopy(results),
            )
        yield dict(type="result", version=self.h.version, records=results)

    def run(self, records, allow_remote=False):
        for event in self.events(records, allow_remote):
            pass
        return event["records"]


if __name__ == "__main__":
    import argparse, sys

    p = argparse.ArgumentParser()
    p.add_argument("workflow")
    p.add_argument("--model")
    p.add_argument("--allow-remote", action="store_true")
    a = p.parse_args()
    model = None
    if a.model:
        from ark import Ark

        model = Ark(a.model)
    cfg = json.loads(open(a.workflow, encoding="utf-8-sig").read())
    flow = Flow(cfg, Harness(), model=model)
    sys.stdin.reconfigure(encoding="utf-8-sig")
    sys.stdout.reconfigure(encoding="utf8")
    for line in sys.stdin:
        for item in flow.run([json.loads(line)], a.allow_remote):
            print(json.dumps(item, ensure_ascii=False))
