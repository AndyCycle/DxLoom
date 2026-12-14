import unittest, tempfile, json
from server import Registry
from harness import Harness, DEFAULT_RULES, case, engine, load, Path


class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.h = Harness()
        cls.free = Harness(None, cls.h.catalog)

    def test_all(self):
        for q, k in self.h.alias.items():
            v = self.h.run(case(q))
            self.assertFalse(v["writeback"])
            if k not in ["NEW64", "NEW65"]:
                self.assertEqual([x["id"] for x in v["candidates"]], [k], q)

    def test_protect(self):
        for q in [
            "早产儿",
            "低出生体重儿",
            "无胎膜早破",
            "未见子痫",
            "否认糖尿病",
            "既往巨大儿",
        ]:
            self.assertEqual(self.h.run(case(q))["status"], "blocked")
        self.assertFalse(
            self.h.run(case("辅助生殖妊娠", conception="自然受孕"))["candidates"]
        )
        self.assertFalse(self.h.run(case("血性羊水"))["proxy"])
        self.assertFalse(self.h.run(case("高龄经产妇"))["candidates"])
        self.assertEqual(self.h.run(case("脐带绕颈"))["proxy"]["id"], "PR01")
        self.assertEqual(
            self.h.run(case("早产", delivery="剖宫产"))["candidates"][0]["id"], "NEW10"
        )
        self.assertEqual(
            self.h.run(case("早产", delivery="剖宫产", onset="自然临产"))["candidates"][
                0
            ]["id"],
            "PT1",
        )
        self.assertEqual(self.h.run(case("产后出血"))["status"], "review")
        self.assertEqual(
            self.h.run(case("低钾血症", subject="newborn"))["status"], "blocked"
        )

    def test_endo(self):
        for ctx, p in [
            ([], True),
            (["甲减"], False),
            (["孕前糖尿病"], False),
            (["甲型流感"], True),
            (["否认GDM"], False),
        ]:
            self.assertEqual(
                bool(
                    self.h.run(case(engine.ENDO[0], field="孕期风险项", context=ctx))[
                        "proxy"
                    ]
                ),
                p,
            )

    def test_bad_models(self):
        for response in [[0], ["1"], [999], [True], [1, 1], None, {}, [2]]:
            o = self.free.run(case("低钾血症", allow_remote=True), lambda *_: response)
            self.assertFalse(o["suggested"])
            self.assertEqual(o["status"], "review")

        def broken(*args):
            raise TimeoutError()

        self.assertTrue(
            self.free.run(case("低钾血症", allow_remote=True), broken)["lookup"]
        )
        self.assertNotIn(
            "ranked", self.free.run(case("低钾血症"), lambda *_: [1])["trace"]
        )

    def test_update(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "db"
            p.write_bytes(DEFAULT_RULES.read_bytes())
            reg = Registry(p)
            old = reg.current
            db = load(p)
            db["rules"]["M01"]["terms"].append("巨大儿")
            p.write_text(json.dumps(db))
            self.assertIs(reg.get(), old)
            self.assertTrue(reg.error)
            db["rules"]["M01"]["terms"][-1] = "测试别名"
            p.write_text(json.dumps(db))
            self.assertIn("测试别名", reg.get().alias)
            self.assertIsNone(reg.error)
            db["rules"]["M01"]["cn"] = "O00.000"
            p.write_text(json.dumps(db))
            self.assertIn("测试别名", reg.get().alias)
            self.assertTrue(reg.error)

    def test_hooks(self):
        h = Harness(catalog=self.h.catalog, stages=[lambda x: "自定义条件"])
        self.assertEqual(h.run(case("子痫"))["reason"], "自定义条件")


if __name__ == "__main__":
    unittest.main()
