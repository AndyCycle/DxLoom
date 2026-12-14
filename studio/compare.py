"""Fixed synthetic cases; replay the same no-dictionary response for each fallback."""

from harness import Harness, case, P, load
from ark import Ark
import csv, json, sys, time, urllib.error, urllib.request
from concurrent.futures import ThreadPoolExecutor
from collections import Counter

MODELS = [
    "doubao-seed-" + m
    for m in ("2-0-mini-260428", "2-0-lite-260428", "2-1-pro-260628", "2-1-pro-260915")
]


def setup():
    global rows, h, free
    with (P / "evaluation_v14.tsv").open(encoding="utf8") as file:
        rows = list(csv.DictReader(file, delimiter="\t"))
    h = Harness()
    free = Harness(None, h.catalog)
    if not any(v["mms"] for v in h.rules.values()):
        raise ValueError("需要本地双码字典和标准目录，详情见评测说明。")
    if not all(
        x["cn"] == "-"
        or x["cn"] in h.catalog.data["cn"]
        and x["mms"] in h.catalog.data["mms"]
        for x in rows
    ):
        raise ValueError("参考码与目录不匹配")


def pair(x):
    return [x.get("cn"), x.get("mms")]


def raw(ark, question):
    body = dict(
        model=ark.model,
        thinking={"type": "disabled"},
        temperature=0,
        max_tokens=120,
        messages=[
            dict(
                role="system",
                content='母方产科诊断。给出中国医保ICD-10 2.0临床码（完整扩展码）及 WHO ICD-11 MMS 2025-01 叶码。不要臆测未记录的条件，不确定填null。只输出JSON对象，cn和mms的值为编码字符串或null。格式 {"cn":null,"mms":null}。',
            ),
            dict(role="user", content=question),
        ],
    )
    req = urllib.request.Request(
        "https://ark.cn-beijing.volces.com/api/v3/chat/completions",
        json.dumps(body).encode(),
        {"Authorization": "Bearer " + ark.key, "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=45) as f:
        data = json.load(f)
    got = json.loads(
        data["choices"][0]["message"]["content"]
        .strip()
        .removeprefix("```json")
        .removesuffix("```")
    )
    if (
        not isinstance(got, dict)
        or not {"cn", "mms"} <= got.keys()
        or any(c is not None and not isinstance(c, str) for c in pair(got))
    ):
        raise ValueError("bad shape")
    return pair(got)


def collect(name):
    ark = Ark(name)
    pred = []
    path = P / "results_v14" / f"{name}.json"
    path.parent.mkdir(exist_ok=True)

    for i, x in enumerate(rows):
        d = free.run(case(x["text"], allow_remote=True), ark)
        err = None
        p = [None, None]
        if d["status"] != "blocked":
            try:
                p = raw(ark, x["text"])
            except Exception as e:
                err = type(e).__name__
        pred.append(dict(raw=p, raw_error=err))
        pred[i].update(
            catalog=pair({v["system"]: v["code"] for v in d["suggested"]}),
            trace=d["trace"],
            blocked=d["status"] == "blocked",
        )
        if i % 10 == 0:
            print(name, i, d["trace"], flush=True)
        time.sleep(0.1)
    path.write_text(json.dumps(pred, indent=1), encoding="utf8")


def score(name):
    pred = load(P / "results_v14" / f"{name}.json")
    if len(rows) != len(pred):
        raise ValueError(name)
    result = {}
    for arm in ["raw", "catalog", "dictionary"]:
        totals = Counter()
        for i, (x, r) in enumerate(zip(rows, pred)):
            d = h.run(case(x["text"]), lookup=False)
            hits = d["candidates"]
            use = arm == "dictionary" and len(hits) == 1
            y = pair(hits[0]) if use else r["raw" if arm == "raw" else "catalog"]
            if x["cn"] == "-":
                totals["blocked"] += int(
                    not any(y) and r["blocked"] and d["status"] == "blocked"
                )
                continue
            totals["n"] += 1
            totals["rule"] += int(use)
            totals["error"] += int(
                bool(r["raw_error"])
                if arm == "raw"
                else not use and any(t.startswith("model_rejected") for t in r["trace"])
            )
            totals["partial"] += int(bool(y[0]) != bool(y[1]))
            totals["returned"] += int(all(y))
            totals["valid"] += int(
                y[0] in h.catalog.data["cn"] and y[1] in h.catalog.data["mms"]
            )
            totals["correct"] += int(y == pair(x))
            totals["cn_correct"] += int(y[0] == x["cn"])
            totals["mms_correct"] += int(y[1] == x["mms"])
            totals["hit_correct" if hits else "miss_correct"] += int(y == pair(x))
        result[arm] = dict(
            totals,
            coverage=round(100 * totals["returned"] / totals["n"], 1),
            accuracy=round(100 * totals["correct"] / totals["returned"], 1)
            if totals["returned"]
            else None,
            overall=round(100 * totals["correct"] / totals["n"], 1),
        )
    return result


if __name__ == "__main__":
    setup()
    if "--run" in sys.argv:
        with ThreadPoolExecutor(4) as ex:
            list(ex.map(collect, MODELS))
    report = {m: score(m) for m in MODELS}
    print(json.dumps(report))
    (P / "comparison_v14.json").write_text(
        json.dumps(report, indent=2), encoding="utf8"
    )
