from workflow import Flow, Harness, case
import unittest


class FlowTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.h = Harness()

    def make(self, steps, model=None, **extra):
        return Flow(
            dict(
                steps=[{"type": s} if isinstance(s, str) else s for s in steps], **extra
            ),
            self.h,
            model=model,
        )

    def test_stage_order(self):
        for steps in [
            ["model"],
            ["custom"],
            ["catalog", "maternal"],
            ["review", "filter"],
            ["maternal", "maternal"],
        ]:
            with self.assertRaises(ValueError):
                self.make(steps)
        with self.assertRaises(ValueError):
            self.make(["maternal"], profile="general")

    def test_external(self):
        data = [{"text": "示例", "cn": "O42.900"}]
        f = self.make(["custom", "review"], profile="general", dictionary=data)
        rows = f.run(["示例", "未见示例", "GDM"])
        self.assertEqual(rows[0]["candidates"][0]["cn"], "O42.900")
        self.assertEqual(rows[1]["status"], "blocked")
        self.assertFalse(rows[2]["candidates"])
        with self.assertRaises(ValueError):
            self.make(["custom"], dictionary=data + data)
        with self.assertRaises(ValueError):
            self.make(["custom"], dictionary=[{"text": "test", "cn": "INVALID"}])
        self.assertEqual(
            self.make(["custom"], profile="newborn", dictionary=data).run(["示例"])[0][
                "status"
            ],
            "blocked",
        )

    def test_filter(self):
        f = self.make(
            [
                dict(type="filter", field="text", op="exclude", value="高血压"),
                "maternal",
                "catalog",
            ]
        )
        ev = list(f.events(["妊娠期高血压", "妊娠剧吐"]))
        self.assertEqual(len(ev), 8)
        self.assertEqual(ev[2]["ran"], 2)
        self.assertEqual(ev[4]["ran"], 1)
        self.assertEqual(ev[-1]["records"][1]["candidates"][0]["cn"], "O21.900x003")

    def test_protected(self):
        f = self.make(["maternal", "catalog", "model"])
        for x in [case("高龄经产妇"), case("试管婴儿", conception="自然受孕")]:
            d = f.run([x])[0]
            self.assertFalse(d["lookup"])
            self.assertFalse(d["suggested"])

    def test_model(self):
        called = []

        def stub(q, hits):
            called.append(q)
            return [1]

        f = self.make(["catalog", "model"], stub)
        f.run(["胎膜早破"])
        self.assertFalse(called)
        o = f.run(["胎膜早破", "否认胎膜早破", "姓名张三胎膜早破"], True)
        self.assertEqual(called, ["胎膜早破"])
        self.assertEqual(o[0]["suggested"][0]["code"], "O42.900")

    def test_mapping(self):
        for q, c in [
            ("眼底病变", "H47.300x012"),
            ("妊娠剧吐", "O21.900x003"),
            ("TAPS", "O43.000x006"),
            ("绒毛膜羊膜炎", "O41.100x001"),
        ]:
            hit = self.h.run(case(q))["candidates"][0]
            self.assertEqual(hit["cn"], c)
            self.assertEqual(hit["cn_parent"], self.h.catalog.mapping[c])


if __name__ == "__main__":
    unittest.main()
