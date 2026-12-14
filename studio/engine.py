from common import normalize
import re
from contextvars import ContextVar

ENDO = [
    "无需药物治疗的糖尿病、甲状腺疾病、垂体泌乳素瘤等",
    "需药物治疗的糖尿病、甲状腺疾病、垂体泌乳素瘤",
]
PLAC = "凶险性前置胎盘，胎盘早剥"
thy = re.compile(
    r"甲状|甲亢|甲减|甲低|甲功|甲抗|甲腺|桥本|Graves|垂体|泌乳素瘤|高泌乳素|高催乳素|催乳素瘤|Hashimoto|甲炎|甲瘤",
    re.I,
)
gdm = re.compile(r"妊娠(?:期)?糖尿病|(?:^|[^A-Za-z])GDM(?:$|[^A-Za-z])", re.I)
other = re.compile(
    r"孕前糖尿病|糖尿病合并妊娠|(?:1|2|一|二|I|II)型糖尿病|PGDM|糖尿病前期|糖耐|空腹血糖受损|原有糖尿病",
    re.I,
)
uncertain = re.compile(
    r"待排|排除|未见|疑似|可疑|病史|既往|家族|否认|待查|可能|考虑|[?？]|无糖尿病|无妊娠期糖尿病|糖尿病史"
)


def endocrine(ctx):
    terms = [
        normalize(t)
        for t in ctx
        if t.strip() not in ("", "无", "无特殊", "-", "不详", "无异常", "未填", "nan")
    ]
    evidence = [
        t for t in terms if thy.search(t) or re.search("糖尿|血糖|糖耐|GDM|DM", t, re.I)
    ]
    alt = any(thy.search(t) for t in evidence)
    explicit = any(gdm.search(t) and not uncertain.search(t) for t in evidence)
    competing = any(
        other.search(t) or (uncertain.search(t) and re.search("糖尿|GDM", t, re.I))
        for t in evidence
    )
    if competing:
        return "冲突或其他糖代谢线索", None
    if explicit:
        return "跨列明示并存" if alt else "跨列明示", "DM03"
    if alt:
        return "甲状腺或垂体线索", None
    if evidence:
        return "糖代谢类型不明", None
    return ("排除法推断" if terms else "背景缺失推断"), "DM03"


active = ContextVar("active")


def catalog():
    return active.get()


def match(text):
    t = normalize(text)
    if re.fullmatch(
        r"(?:脐带)?绕颈(?:\(?\s*(?:至少)?[123456一二三四五六两IV]+周?\)?)?|脐带缠绕\(脐带?绕颈[123456一二三四五六两IV]+周\)|脐带缠绕\(绕颈[123456一二三四五六两IV]+周\)",
        t,
    ):
        return "NEW05"
    if re.fullmatch("(?:妊娠期糖尿病|GDM)\\(?A[12]级?\\)?", t, re.I):
        return "DM03"
    if t in ["凶险型前置胎盘", "凶险性前置胎盘"]:
        return "NEW26"
    if t in ["胎盘早剥I级", "胎盘早剥II级", "胎盘早剥III级", "重度胎盘早剥"]:
        return "OB11"
    if t in ["中央性前置胎盘"]:
        return "OB38"
    if t in ["前置胎盘出血"]:
        return "OB14"
    return catalog()[1].get(t.casefold())


def decide(
    text, field, context=(), subject="maternal", delivery="", conception="", onset=""
):
    rules, _ = catalog()
    out = {"ids": [], "basis": "待独立复核", "proxy": None}
    if subject != "maternal" or field not in ["孕期风险项", "手术适应症", "产科合并症"]:
        out["basis"] = "主体或字段待核"
        return out
    t = normalize(text)
    risk = field == "孕期风险项"
    if risk and t in [normalize(v) for v in ENDO]:
        state, key = endocrine(context)
        out["basis"] = state
        if key and "推断" in state:
            out["proxy"] = "PR03"
        elif key:
            out["ids"] = [key]
        return out
    if risk and t == normalize(PLAC):
        keys = [match(x) for x in context]
        out["ids"] = list(
            dict.fromkeys(
                k
                for k in keys
                if k
                in [
                    "NEW26",
                    "NEW27",
                    "OB11",
                    "OB12",
                    "OB13",
                    "OB14",
                    "OB15",
                    "OB16",
                    "OB38",
                    "OB39",
                    "OB40",
                    "NEW44",
                ]
            )
        )
        out["basis"] = "胎盘跨列支持" if out["ids"] else "胎盘混合项待核"
        return out
    if t in [
        "无",
        "无特殊",
        "-",
        "无异常",
        "无合并症",
        "无手术适应症",
        "无高危因素",
        "否认",
        "无。",
        "社会因素",
        "社会因素要求",
        "个人要求",
        "本人要求",
        "要求剖宫产",
        "家属要求",
        "社会心理因素",
        "孕妇及家属要求",
    ]:
        out["basis"] = "无阳性诊断或决策背景"
        return out
    if t in ["血性羊水查因", "血性羊水2"]:
        out["basis"] = "羊水待核"
        return out
    k = match(t)
    if k:
        out["ids"] = [k]
        out["basis"] = (
            "风险项语义"
            if risk
            else ("指征语义" if field == "手术适应症" else "诊断语义")
        )
        if k in ("NEW10", "NEW63"):
            cs = "剖宫产" in delivery
            vaginal = delivery.startswith(
                ("顺产", "自然分娩", "产钳", "胎头吸引", "臀助产")
            )
            out["basis"] = (
                "早产·"
                + ("剖宫产" if cs else "阴道分娩" if vaginal else "途径未明")
                + "·"
                + (onset or "临产方式未明")
            )
            if onset == "自然临产":
                out["ids"] = ["PT1" if cs else "LB04"]
            elif onset == "非自然临产" and cs:
                out["ids"] = ["PT2"]
            elif onset == "引产" and not cs:
                out["ids"] = ["PT3"]
            elif vaginal and not onset:
                out["ids"] = ["NEW63"]
            elif cs:
                out["ids"] = ["NEW10"]
        if k in ("NEW28", "NEW42", "NEW66"):
            out["basis"] = "受孕方式·" + (
                "冲突待核"
                if conception == "自然受孕"
                else "助孕"
                if conception == "助孕"
                else "未明"
            )
            if conception == "自然受孕":
                out["ids"] = []
        if k == "NEW02":
            out["basis"] = "羊水性状·早破代理暂缓"
            if any(match(x) == "OB07" for x in context):
                out["basis"] = "同列或跨列另见早破"
        if k == "NEW05":
            out["proxy"] = "PR01"
        if k in ("NEW64", "NEW65"):
            out.update(ids=[], basis="监督目的待核")
        if k == "NEW01":
            out["basis"] = "仅医保同名"
        return out
    if risk:
        out["basis"] = "风险条件保留"
    elif uncertain.search(t) or re.search(
        "术后|史|阳性|携带|定植|≥|≤|或|、|未明|不详|未见|否认", t
    ):
        out["basis"] = "限定或多义待核"
    return out


def query(x):
    out = decide(
        x["text"],
        x["field"],
        x.get("context", []),
        x.get("subject", "unknown"),
        x.get("delivery") or "",
        x.get("conception"),
        x.get("onset") or "",
    )
    if x.get("assertion") != "affirmed" or x.get("time") != "current":
        out = {"ids": [], "proxy": None, "basis": "断言或时间待核"}
    rules, _ = catalog()
    return dict(
        id=x["id"],
        **out,
        semantic=[rules[k] for k in out["ids"]],
        research_proxy=rules.get(out["proxy"]),
        clinical_confirmation=False,
        writeback=False,
    )
