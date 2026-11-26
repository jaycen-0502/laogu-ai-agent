import unittest
from agent.vision_inspector import VisionInspector
from agent.x_automation_engine import AutomationConfig


class TestVisionInspector(unittest.TestCase):
    def setUp(self):
        self.inspector = VisionInspector(enable_network_vision=False)

    def test_default_avatar_rejection(self):
        # 1. 默认头像识别排斥
        bad_avatars = [
            "https://abs.twimg.com/sticky/default_profile_images/default_profile_normal.png",
            "https://pbs.twimg.com/profile_images/silhouette.png",
            "https://pbs.twimg.com/egg_normal.jpg",
        ]
        for av in bad_avatars:
            ok, reason = VisionInspector.inspect_local_heuristics(avatar_url=av)
            self.assertFalse(ok)
            self.assertIn("默认初始头像", reason)

    def test_real_avatar_acceptance(self):
        # 2. 正常个性头像放行
        ok, reason = VisionInspector.inspect_local_heuristics(avatar_url="https://pbs.twimg.com/profile_images/184829103/my_gtr_normal.jpg")
        self.assertTrue(ok)

    def test_alt_entity_detection(self):
        # 3. 推特官方 Alt 实体标签：广告拦截 vs 车辆放行
        ad_alts = ["Poster for weekend event", "Flyer with QR code", "チラシ"]
        for alt in ad_alts:
            ok, reason = VisionInspector.inspect_local_heuristics(
                avatar_url="https://pbs.twimg.com/profile_images/custom.jpg",
                image_alts=[alt]
            )
            self.assertFalse(ok)
            self.assertIn("广告海报", reason)

        car_alts = ["Image shows a black sedan parked outdoors", "自動車のフロント", "Custom motorcycle"]
        for alt in car_alts:
            ok, reason = VisionInspector.inspect_local_heuristics(
                avatar_url="https://pbs.twimg.com/profile_images/custom.jpg",
                image_alts=[alt]
            )
            self.assertTrue(ok)
            self.assertIn("车辆实体", reason)

    def test_cache_mechanism(self):
        # 4. 内存缓存机制
        res1 = self.inspector.inspect_candidate_sync(
            handle="test_driver_jp",
            avatar_url="https://pbs.twimg.com/profile_images/car123.jpg",
            image_alts=["Red sports car"]
        )
        self.assertTrue(res1[0])

        res2 = self.inspector.inspect_candidate_sync(
            handle="test_driver_jp",
            avatar_url="https://pbs.twimg.com/profile_images/car123.jpg"
        )
        self.assertTrue(res2[0])

    def test_automation_config_vision_field(self):
        # 5. AutomationConfig 配置集成
        cfg = AutomationConfig.from_mapping({
            "vision_filter_enabled": True,
        })
        self.assertTrue(cfg.vision_filter_enabled)


if __name__ == "__main__":
    unittest.main()
