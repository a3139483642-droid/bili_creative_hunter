import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import run
from hunter.bilibili import collect_video_asset, discovery_failure_message
from hunter.config import Config
from hunter.prompts import (
    PromptValidationError,
    export_prompt_artifacts,
    validate_hyperframes_artifact,
    validate_minimax_h3_artifact,
)


def _sample_hyperframes(duration: int = 24) -> dict:
    return {
        "route": "/hyperframes",
        "target_duration_seconds": duration,
        "resolution": "1920x1080",
        "fps": 30,
        "spec": f"{duration}-second 1920x1080 video at 30fps. High-contrast obsidian (#0b0f19) and warm amber (#f59e0b) kinetic explainer.",
        "beats": [
            "Beat 1 (0.0-6.0s): Opening typographic hook snaps in from center with 1.2s hold.",
            "Beat 2 (6.0-16.0s): Three sequential motion cards slide left-to-right illustrating the core turnaround.",
            f"Beat 3 (16.0-{duration}.0s): Closing summary card holds on CTA tagline.",
        ],
        "copy": '"3秒定胜负 / 原创节奏拆解" / "收藏备用"',
        "technique": "Adapt `kinetic-type` and `captions-overlay` blocks; GSAP seek-driven timelines; subtle synth BGM at -18dB.",
        "negatives": "No narration, no copied source footage or characters, no unseeded randomness.",
    }


def _sample_minimax_h3(duration: int = 24) -> dict:
    return {
        "mode": "T2VA",
        "target_duration_seconds": duration,
        "integrated_multimodal_description": (
            "[Shot 1] Cinematic, live-action, a medium shot frames an original studio desk lit by warm amber practical lamps as a young designer with a crisp, energetic voice (S1) taps a wooden prototype and says: "
            "<d>[Chinese] 别急，看这个三秒反转。</d> The camera pushes in with small amplitude at slow speed toward the glowing sketchpad reading \"3s Hook\". "
            "[Shot 2] At 00:08.500, the camera cuts to a macro close-up of mechanical gears locking cleanly into place as the camera trucks right with small amplitude at slow speed. "
            "[Shot 3] At 00:16.000, the shot switches to a wider overhead table view showing the completed original diorama glowing warmly while (S1) adds: <d>[Chinese] 节奏对了，故事就成立。</d>"
        ),
        "overall_soundscape": "Soft studio room tone surrounds crisp wooden taps, metallic gear clicks, and a gentle paper rustle.",
        "non_diegetic_music": "A minimalist plucky marimba and muted bass groove at a brisk tempo, resolving cleanly on the final chime.",
    }


def _sample_analysis(bvid: str = "BV1test12345", duration: int = 24) -> dict:
    return {
        "视频BVID": bvid,
        "创意名称": "三秒结构反转短片",
        "推荐理由": "节奏紧凑且 24 秒完播友好。",
        "关键时间戳": [
            {"时间": "00:00.00", "证据": "开场钩子动作与台词同步切入", "可用于研究": "3秒内建立悬念"},
            {"时间": "00:08.50", "证据": "特写切镜制造视觉反转", "可用于研究": "中段节奏加速"},
        ],
        "视频核心内容": "24秒短平快视觉反转演示。",
        "视听与节奏拆解": {
            "画面与运镜": "中景慢推切微距横移再切俯拍收尾",
            "音频台词与配乐": "简短人声钩子配合清脆机械音效与轻快节奏配乐",
            "剪辑与情绪节奏": "前8秒铺垫，中段快切反转，尾段定格留白",
        },
        "值得学习的部分": ["3秒钩子", "音画卡点"],
        "创意说明": "迁移三段式节奏到原创设计工作室微缩装置故事。",
        "与历史创意的关系": "不使用历史创意去重",
        "新增创意或知识": "将节奏拆为 HyperFrames 动效版与 MiniMax-H3 实拍音画版。",
        "原创改造要求": ["全部角色、道具、台词与场景均原创重设"],
        "禁止直接复制的元素": ["原视频画面、人物形象与原台词"],
        "HyperFrames提示词产物": _sample_hyperframes(duration),
        "MiniMax_H3提示词产物": _sample_minimax_h3(duration),
        "内容理解置信度": 0.92,
        "创意有效性置信度": 0.85,
        "AI制作可用性": 0.9,
        "版权与模仿风险": 0.2,
    }


class PromptsAndPipelineTests(unittest.TestCase):
    def test_config_defaults_to_10_45s_and_requires_no_deepseek_key(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {}, clear=True):
            cfg = Config.load(Path(directory))
            self.assertEqual(cfg.min_duration, 10)
            self.assertEqual(cfg.max_duration, 45)
            self.assertEqual(cfg.analysis_engine, "agent_native_video_recognition")

    def test_config_rejects_out_of_range_duration(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {"BILI_MAX_DURATION": "60"}, clear=True):
            with self.assertRaisesRegex(RuntimeError, "10-45"):
                Config.load(Path(directory))

    def test_discovery_message_reflects_10_45_seconds(self):
        msg = discovery_failure_message({"接口请求数": 1, "接口错误": [], "时长范围秒": "10-45"})
        self.assertIn("10-45秒", msg)

    def test_hyperframes_validation_and_rendering(self):
        artifact = validate_hyperframes_artifact(_sample_hyperframes(24))
        self.assertIn("[route] /hyperframes", artifact["prompt"])
        self.assertIn("[spec]", artifact["prompt"])
        self.assertIn("[beats]", artifact["prompt"])
        self.assertIn("[copy]", artifact["prompt"])
        self.assertIn("[technique]", artifact["prompt"])
        self.assertIn("[negatives]", artifact["prompt"])

        bad = _sample_hyperframes(60)
        with self.assertRaises(PromptValidationError):
            validate_hyperframes_artifact(bad)

    def test_minimax_h3_validation_and_rendering(self):
        artifact = validate_minimax_h3_artifact(_sample_minimax_h3(24))
        prompt = artifact["prompt"]
        self.assertLess(prompt.index("integrated_multimodal_description:"), prompt.index("overall_soundscape:"))
        self.assertLess(prompt.index("overall_soundscape:"), prompt.index("non_diegetic_music:"))

        bad_shot1 = _sample_minimax_h3(24)
        bad_shot1["integrated_multimodal_description"] = "[Shot 1] At 00:00.000, wrong timestamp on shot 1."
        with self.assertRaises(PromptValidationError):
            validate_minimax_h3_artifact(bad_shot1)

        bad_order = _sample_minimax_h3(24)
        bad_order["integrated_multimodal_description"] = (
            "[Shot 1] Opening. [Shot 2] At 00:10.000, cut. [Shot 3] At 00:09.000, backwards cut."
        )
        with self.assertRaises(PromptValidationError):
            validate_minimax_h3_artifact(bad_order)

    def test_collect_video_asset_downloads_mp4_without_ffmpeg(self):
        with tempfile.TemporaryDirectory() as directory:
            session = Mock()
            view_resp = Mock(json=Mock(return_value={"code": 0, "data": {"desc": "简介", "cid": 999}}))
            player_resp = Mock(json=Mock(return_value={"code": 0, "data": {"subtitle": {"subtitles": []}}}))
            play_resp = Mock(json=Mock(return_value={"code": 0, "data": {"durl": [{"url": "https://cdn.example/v.mp4"}]}}))
            media_resp = Mock()
            media_resp.__enter__ = Mock(return_value=media_resp)
            media_resp.__exit__ = Mock(return_value=False)
            media_resp.iter_content = Mock(return_value=[b"\x00\x00\x00\x18ftypmp42TESTVIDEO"])
            session.get.side_effect = [view_resp, player_resp, play_resp, media_resp]

            video = {"bvid": "BV1mp4test", "url": "https://www.bilibili.com/video/BV1mp4test", "duration": 20}
            out = collect_video_asset(session, video, Path(directory))
            self.assertTrue(Path(out["video_path"]).exists())
            self.assertEqual(out["analysis_mode"], "native_video_recognition")
            self.assertNotIn("frames", out)

    def test_finalize_writes_separated_prompt_artifacts_and_result_json(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest_path = root / "workspace" / "batches" / "run001" / "manifest.json"
            manifest_path.parent.mkdir(parents=True)
            video_file = manifest_path.parent / "videos" / "BV1test12345.mp4"
            video_file.parent.mkdir(parents=True)
            video_file.write_bytes(b"mp4bytes")

            manifest = {
                "运行ID": "run001",
                "运行时间": 1796000000,
                "数据模式": "public",
                "videos": [{
                    "bvid": "BV1test12345",
                    "title": "测试短视频",
                    "url": "https://www.bilibili.com/video/BV1test12345",
                    "author": "测试作者",
                    "mid": 12345,
                    "pubdate": 1795900000,
                    "duration": 24,
                    "stat": {"view": 200000, "like": 10000},
                    "pool_sources": ["热门视频"],
                    "video_path": str(video_file),
                }],
            }
            manifest_path.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")

            analyses_path = manifest_path.parent / "analyses.json"
            analyses_path.write_text(
                json.dumps({"analyses": [_sample_analysis("BV1test12345", 24)]}, ensure_ascii=False),
                encoding="utf-8",
            )

            output_path = root / "result.json"
            args = Mock(finalize=str(analyses_path), manifest=str(manifest_path), output=str(output_path))
            cfg = Config.load(root)
            code = run._finalize_batch(args, root, cfg)
            self.assertEqual(code, 0)

            payload = json.loads(output_path.read_text(encoding="utf-8"))
            self.assertEqual(payload["成功深度分析数"], 1)
            item = payload["results"][0]
            self.assertNotIn("完整AI视频制作指令", item)
            self.assertIn("HyperFrames提示词产物", item)
            self.assertIn("MiniMax_H3提示词产物", item)

            hf_file = root / item["HyperFrames提示词产物"]["artifact_file"]
            h3_file = root / item["MiniMax_H3提示词产物"]["artifact_file"]
            self.assertTrue(hf_file.exists())
            self.assertTrue(h3_file.exists())
            self.assertIn("[route] /hyperframes", hf_file.read_text(encoding="utf-8"))
            self.assertIn("integrated_multimodal_description:", h3_file.read_text(encoding="utf-8"))
            self.assertTrue((root / "prompts" / "latest" / "hyperframes_all.md").exists())
            self.assertTrue((root / "prompts" / "latest" / "minimax_h3_all.txt").exists())


if __name__ == "__main__":
    unittest.main()
