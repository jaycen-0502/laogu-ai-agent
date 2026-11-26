import sys
import unittest
from pathlib import Path

# Ensure paths
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agent.x_automation_engine import AccountFilterGuard, AutomationConfig
from desktop.controller import DesktopController


class TestCustomFilterSwitches(unittest.TestCase):
    def setUp(self):
        self.depression_bio = "うつ病療養中 精神疾患闘病アカウント パニック障害 境界知能"
        self.underage_bio = "08（16）通信制高校生 受験生"
        self.link_user_url = "https://marshmallow-qa.com/sample"
        self.link_bio = "質問箱はこちら https://odaibako.net/u/test"

    def test_mental_health_switch(self):
        # 1. 默认开启 (True) -> 拦截
        cfg_enabled = AutomationConfig(filter_mental_health_accounts=True)
        filtered, reason = AccountFilterGuard.check_candidate_account(
            name="闘病中",
            handle="test_dep",
            card_or_dom_text=self.depression_bio,
            config=cfg_enabled,
        )
        self.assertTrue(filtered)
        self.assertIn("抑郁", reason)

        # 2. 自定义关闭 (False) -> 放行
        cfg_disabled = AutomationConfig(filter_mental_health_accounts=False)
        filtered, _ = AccountFilterGuard.check_candidate_account(
            name="闘病中",
            handle="test_dep",
            card_or_dom_text=self.depression_bio,
            config=cfg_disabled,
        )
        self.assertFalse(filtered)

    def test_underage_switch(self):
        # 1. 默认开启 (True) -> 拦截
        cfg_enabled = AutomationConfig(filter_underage_and_youth=True)
        filtered, reason = AccountFilterGuard.check_candidate_account(
            name="ひま",
            handle="hima_200801",
            card_or_dom_text=self.underage_bio,
            config=cfg_enabled,
        )
        self.assertTrue(filtered)
        self.assertTrue("23岁" in reason or "学生" in reason or "0几后" in reason or "低龄" in reason)

        # 2. 自定义关闭 (False) -> 放行
        cfg_disabled = AutomationConfig(filter_underage_and_youth=False)
        filtered, _ = AccountFilterGuard.check_candidate_account(
            name="ひま",
            handle="hima_200801",
            card_or_dom_text=self.underage_bio,
            config=cfg_disabled,
        )
        self.assertFalse(filtered)

    def test_links_switch(self):
        # 1. 默认开启 (True) -> 拦截
        cfg_enabled = AutomationConfig(filter_accounts_with_links=True)
        filtered, reason = AccountFilterGuard.check_candidate_account(
            name="質問箱受付中",
            handle="marshmallow_user",
            card_or_dom_text=self.link_bio,
            user_url=self.link_user_url,
            config=cfg_enabled,
        )
        self.assertTrue(filtered)
        self.assertTrue("外链" in reason or "外部链接" in reason or "网站" in reason)

        # 2. 自定义关闭 (False) -> 放行
        cfg_disabled = AutomationConfig(filter_accounts_with_links=False)
        filtered, _ = AccountFilterGuard.check_candidate_account(
            name="質問箱受付中",
            handle="marshmallow_user",
            card_or_dom_text=self.link_bio,
            user_url=self.link_user_url,
            config=cfg_disabled,
        )
        self.assertFalse(filtered)

    def test_empty_dict_url_not_blocked(self):
        cfg_enabled = AutomationConfig(filter_accounts_with_links=True)
        # 针对 Twitter GraphQL 在没有外链时返回 {'url': ''} 或 "{'url': ''}" 字符串的容错测试
        filtered1, reason1 = AccountFilterGuard.check_candidate_account(
            name="車好き",
            handle="car_fan",
            card_or_dom_text="愛車とドライブの記録",
            user_url="{'url': ''}",
            urls=["{'url': ''}"],
            config=cfg_enabled,
        )
        self.assertFalse(filtered1, f"Empty dict url string should not be filtered, got: {reason1}")

        filtered2, reason2 = AccountFilterGuard.check_candidate_account(
            name="車好き2",
            handle="car_fan2",
            card_or_dom_text="愛車とドライブの記録2",
            user_url={"url": ""},
            urls=[{"url": ""}],
            config=cfg_enabled,
        )
        self.assertFalse(filtered2, f"Empty dict url object should not be filtered, got: {reason2}")

    def test_controller_blacklist_config_defaults_and_persistence(self):
        controller = DesktopController()
        cfg = controller.get_blacklist_config()
        # Verify defaults are True
        self.assertTrue(cfg.get("filter_mental_health_accounts", False))
        self.assertTrue(cfg.get("filter_underage_and_youth", False))
        self.assertTrue(cfg.get("filter_accounts_with_links", False))

        # Test normalization
        raw_task_cfg = {
            "schedule_mode": "immediate",
            "schedule_type": "once",
            "filter_mental_health_accounts": "false",
            "filter_underage_and_youth": 0,
            "filter_accounts_with_links": True,
        }
        normalized = DesktopController._normalize_profile_task_config(raw_task_cfg)
        self.assertFalse(normalized["filter_mental_health_accounts"])
        self.assertFalse(normalized["filter_underage_and_youth"])
        self.assertTrue(normalized["filter_accounts_with_links"])

    def test_real_user_profiles_with_custom_switches(self):
        # 1. 真实博主测试集
        real_profiles = [
            {
                "handle": "bloom_525",
                "name": "のぞみ",
                "bio": "うつ病/パニック障害/適応障害 闘病垢です",
                "expected_category": "mental",
            },
            {
                "handle": "hima_200801",
                "name": "ひま",
                "bio": "08（16）通信制高校生です",
                "expected_category": "youth",
            },
            {
                "handle": "nozomuok",
                "name": "のぞむ",
                "bio": "精神疾患闘病中。希死念慮あります",
                "expected_category": "mental",
            },
            {
                "handle": "astronaut1249",
                "name": "アストロ",
                "bio": "07(17) 高校生 受験生",
                "expected_category": "youth",
            },
            {
                "handle": "0UFSKGrdlivijJW",
                "name": "限界ちゃん",
                "bio": "境界知能 発達障害 手帳持ち 精神病",
                "expected_category": "mental",
            },
            {
                "handle": "Vanimegahama",
                "name": "めがはま",
                "bio": "社会不適合者 廃人 鬱期 ニート生活",
                "expected_category": "mental",
            },
            {
                "handle": "ststpf",
                "name": "さとう",
                "bio": "OD 自傷癖 メンヘラ メンクリ通院",
                "expected_category": "mental",
            },
            {
                "handle": "nehanakas627",
                "name": "ねはなか",
                "bio": "お題箱はこちら https://odaibako.net/u/nehanakas627",
                "user_url": "https://odaibako.net/u/nehanakas627",
                "expected_category": "link",
            },
        ]

        # 默认全部开启时：所有 8 个问题博主全部被拦截
        default_cfg = AutomationConfig()
        for p in real_profiles:
            is_filtered, reason = AccountFilterGuard.check_candidate_account(
                name=p["name"],
                handle=p["handle"],
                card_or_dom_text=p["bio"],
                user_url=p.get("user_url", ""),
                config=default_cfg,
            )
            self.assertTrue(is_filtered, f"默认开启状态下应该拦截 @{p['handle']}")

        # 正常商业博主：放行
        normal_profile = {
            "name": "東京デザインスタジオ",
            "handle": "tokyo_design_lab",
            "bio": "UI/UXデザインやWeb制作についての知見を発信中。日々の気づきを呟きます。",
        }
        is_normal_filtered, _ = AccountFilterGuard.check_candidate_account(
            name=normal_profile["name"],
            handle=normal_profile["handle"],
            card_or_dom_text=normal_profile["bio"],
            config=default_cfg,
        )
        self.assertFalse(is_normal_filtered, "正常商业博主不应被误伤拦截")

    def test_multilingual_recognition_chinese(self):
        default_cfg = AutomationConfig()
        
        # 1. 中文抑郁与精神疾病测试
        cn_mental = [
            ("小王", "wang_dep", "确诊重度抑郁症，每天吃药，厌世，想死"),
            ("阿琳", "lin_bipolar", "双相情感障碍 躁郁期 偶尔自残割腕"),
            ("小李", "lee_neet", "重度社恐 躺平废人 烂命一条"),
        ]
        for name, handle, bio in cn_mental:
            is_f, reason = AccountFilterGuard.check_candidate_account(name=name, handle=handle, card_or_dom_text=bio, config=default_cfg)
            self.assertTrue(is_f, f"中文抑郁应被拦截: {bio}")
            self.assertIn("抑郁", reason)

        # 2. 中文低龄与在校学生测试
        cn_youth = [
            ("小张", "zhang_19", "19岁在读大学生 大二生 欢迎交流"),
            ("小陈", "chen_05", "05后 高中生 准备迎接高考"),
            ("小赵", "zhao_stu", "女 20岁 04后考研党"),
            ("小林", "lin_high", "高三生 备考中"),
        ]
        for name, handle, bio in cn_youth:
            is_f, reason = AccountFilterGuard.check_candidate_account(name=name, handle=handle, card_or_dom_text=bio, config=default_cfg)
            self.assertTrue(is_f, f"中文低龄/学生应被拦截: {bio}")

        # 3. 中文外链引流测试
        cn_links = [
            ("创作者A", "creator_a", "详细资源请看主页链接 点击领取"),
            ("创作者B", "creator_b", "置顶链接有我的个人小站 https://myblog.com/resource"),
        ]
        for name, handle, bio in cn_links:
            is_f, reason = AccountFilterGuard.check_candidate_account(name=name, handle=handle, card_or_dom_text=bio, config=default_cfg)
            self.assertTrue(is_f, f"中文外链应被拦截: {bio}")

        # 4. 中文正常博主放行
        cn_normal = [
            ("老张", "tech_zhang", "独立全栈开发，分享Python与前端技术实战，记录生活。"),
            ("美食家小陈", "food_chen", "探寻各地美食与烟火气，摄影爱好者。"),
        ]
        for name, handle, bio in cn_normal:
            is_f, _ = AccountFilterGuard.check_candidate_account(name=name, handle=handle, card_or_dom_text=bio, config=default_cfg)
            self.assertFalse(is_f, f"中文正常博主不应被拦截: {bio}")

    def test_multilingual_recognition_english(self):
        default_cfg = AutomationConfig()
        
        # 1. 英文抑郁与精神疾病测试
        en_mental = [
            ("Sarah", "sarah_m", "Diagnosed with depression & anxiety disorder. Daily struggles."),
            ("Alex", "alex_b", "bipolar disorder | survivor of self-harm | adhd & ptsd"),
            ("Emma", "emma_s", "mental health advocate | recovering from anorexia | suicidal thoughts"),
        ]
        for name, handle, bio in en_mental:
            is_f, reason = AccountFilterGuard.check_candidate_account(name=name, handle=handle, card_or_dom_text=bio, config=default_cfg)
            self.assertTrue(is_f, f"英文抑郁应被拦截: {bio}")

        # 2. 英文低龄与在校学生测试
        en_youth = [
            ("John", "john_19", "19yo college student & freshman. Coffee lover."),
            ("Emily", "emily_hs", "age: 18 | high school student | future artist"),
            ("Mike", "mike_u", "21 y/o undergrad studying biology"),
            ("Lucy", "lucy_m", "minor, under 18, please be respectful"),
        ]
        for name, handle, bio in en_youth:
            is_f, reason = AccountFilterGuard.check_candidate_account(name=name, handle=handle, card_or_dom_text=bio, config=default_cfg)
            self.assertTrue(is_f, f"英文低龄/学生应被拦截: {bio}")

        # 3. 英文外链引流测试
        en_links = [
            ("Artist", "art_en", "Check out my art gallery! Link in bio"),
            ("Blogger", "blog_en", "My portfolio: https://carrd.co/myportfolio"),
            ("Creator", "creator_en", "All my links below: linktr.ee/sample"),
        ]
        for name, handle, bio in en_links:
            is_f, reason = AccountFilterGuard.check_candidate_account(name=name, handle=handle, card_or_dom_text=bio, config=default_cfg)
            self.assertTrue(is_f, f"英文外链应被拦截: {bio}")

        # 4. 英文正常博主放行
        en_normal = [
            ("David", "david_dev", "Software engineer and open source contributor. Tweeting about cloud architecture and distributed systems."),
            ("Alice", "alice_product", "Product manager in tech. Interested in UX design and team culture."),
        ]
        for name, handle, bio in en_normal:
            is_f, _ = AccountFilterGuard.check_candidate_account(name=name, handle=handle, card_or_dom_text=bio, config=default_cfg)
            self.assertFalse(is_f, f"英文正常博主不应被拦截: {bio}")

    def test_internal_x_links_not_blocked(self):
        default_cfg = AutomationConfig(filter_accounts_with_links=True)
        # 博主仅在主页附带或在简介中提及 Twitter/X 本身链接，不应被当做外部独立站误杀
        profile_with_internal_x = {
            "name": "设计师小李",
            "handle": "designer_lee",
            "bio": "主账号，副账号请看 https://x.com/designer_lee_backup 欢迎互粉",
            "user_url": "https://twitter.com/designer_lee_backup",
        }
        is_f, reason = AccountFilterGuard.check_candidate_account(
            name=profile_with_internal_x["name"],
            handle=profile_with_internal_x["handle"],
            card_or_dom_text=profile_with_internal_x["bio"],
            user_url=profile_with_internal_x["user_url"],
            config=default_cfg,
        )
        self.assertFalse(is_f, f"推特自身内部链接不应被当做外部链接拦截: {reason}")


if __name__ == "__main__":
    unittest.main()
