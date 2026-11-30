from __future__ import annotations

import argparse
from datetime import datetime
import json
import random
import re
import secrets
import time
import uuid
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path
from typing import Any

from hunter.bilibili import (
    check_public_connection,
    collect_video_asset,
    discover,
    discovery_failure_message,
    public_connection_failure_message,
    public_session,
)
from hunter.config import Config
from hunter.model import FeedbackPreferenceModel, random_analysis_order, stratified_random_pool
from hunter.prompts import (
    HYPERFRAMES_GUIDE,
    HYPERFRAMES_REPO,
    MINIMAX_H3_GUIDE,
    MINIMAX_H3_REPO,
    PromptValidationError,
    REQUIRED_ANALYSIS_FIELDS,
    export_prompt_artifacts,
    validate_hyperframes_artifact,
    validate_minimax_h3_artifact,
)
from hunter.store import Store


def numeric_score(value: object) -> float:
    if isinstance(value, (int, float)):
        number = float(value)
    else:
        text = str(value or "")
        match = re.search(r"(?:0(?:\.\d+)?|1(?:\.0+)?|\d{1,3}(?:\.\d+)?)", text)
        if not match:
            for word, number in (
                ("极高", 0.95),
                ("很高", 0.9),
                ("中高", 0.75),
                ("较高", 0.75),
                ("高", 0.8),
                ("中等", 0.5),
                ("中", 0.5),
                ("较低", 0.3),
                ("低", 0.2),
            ):
                if word in text:
                    return number
            return 0.0
        number = float(match.group())
    return round(min(1.0, max(0.0, number / (100.0 if number > 1 else 1.0))), 4)


def normalize_result(
    result: dict[str, Any],
    *,
    min_duration: int = 10,
    max_duration: int = 45,
) -> dict[str, Any]:
    item = dict(result)
    item.pop("完整AI视频制作指令", None)

    missing = [key for key in REQUIRED_ANALYSIS_FIELDS if key not in item]
    if missing:
        raise PromptValidationError("分析结果缺少必填字段: " + ", ".join(missing))

    item["HyperFrames提示词产物"] = validate_hyperframes_artifact(
        item["HyperFrames提示词产物"],
        min_duration=min_duration,
        max_duration=max_duration,
    )
    item["MiniMax_H3提示词产物"] = validate_minimax_h3_artifact(
        item["MiniMax_H3提示词产物"],
        min_duration=min_duration,
        max_duration=max_duration,
    )

    defaults: dict[str, Any] = {
        "创意名称": "未命名创意",
        "推荐理由": "",
        "关键时间戳": [],
        "视频核心内容": "",
        "视听与节奏拆解": {},
        "值得学习的部分": [],
        "创意说明": "",
        "与历史创意的关系": "不使用历史创意去重",
        "新增创意或知识": "",
        "原创改造要求": [],
        "禁止直接复制的元素": [],
    }
    for key, value in defaults.items():
        if item.get(key) is None:
            item[key] = value
    for key in ("内容理解置信度", "创意有效性置信度", "AI制作可用性", "版权与模仿风险"):
        original = item.get(key, 0)
        if not isinstance(original, (int, float)) and str(original).strip():
            item.setdefault(key + "说明", str(original))
        item[key] = numeric_score(original)
    return item


def download_one(video: dict[str, Any], videos_dir: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    started = time.perf_counter()
    with public_session() as session:
        collect_video_asset(session, video, videos_dir)
    elapsed = time.perf_counter() - started
    diagnostic = {
        "视频BVID": video["bvid"],
        "视频下载耗时秒": round(elapsed, 3),
        "视频文件大小字节": int(video.get("video_size_bytes", 0)),
        "视频时长秒": int(video.get("duration", 0)),
        "字幕条数": len(video.get("subtitles") or []),
    }
    return video, diagnostic


def _build_template_entry(video: dict[str, Any]) -> dict[str, Any]:
    duration = int(video["duration"])
    return {
        "视频BVID": video["bvid"],
        "来源视频标题": video["title"],
        "本地视频路径": video["video_path"],
        "视频时长": duration,
        "创意名称": "",
        "推荐理由": "",
        "关键时间戳": [
            {"时间": "00:00.00", "证据": "", "可用于研究": ""},
        ],
        "视频核心内容": "",
        "视听与节奏拆解": {
            "画面与运镜": "",
            "音频台词与配乐": "",
            "剪辑与情绪节奏": "",
        },
        "值得学习的部分": [],
        "创意说明": "",
        "与历史创意的关系": "不使用历史创意去重",
        "新增创意或知识": "",
        "原创改造要求": [],
        "禁止直接复制的元素": [],
        "HyperFrames提示词产物": {
            "route": "/hyperframes",
            "target_duration_seconds": duration,
            "resolution": "1920x1080",
            "fps": 30,
            "spec": f"{duration}-second 1920x1080 video at 30fps. ...",
            "beats": [
                "Beat 1 (0.0-4.0s): ...",
            ],
            "copy": '"..."',
            "technique": "...",
            "negatives": "No unlicensed IP assets, no copied source text, no unseeded randomness.",
        },
        "MiniMax_H3提示词产物": {
            "mode": "T2VA",
            "target_duration_seconds": duration,
            "integrated_multimodal_description": "[Shot 1] ... [Shot 2] At 00:04.000, the camera cuts to ...",
            "overall_soundscape": "...",
            "non_diegetic_music": "...",
        },
        "内容理解置信度": 0.9,
        "创意有效性置信度": 0.8,
        "AI制作可用性": 0.85,
        "版权与模仿风险": 0.25,
    }


def _collect_batch(args: argparse.Namespace, root: Path, cfg: Config) -> int:
    output_path = Path(args.output)
    if not output_path.is_absolute():
        output_path = root / output_path

    now = int(time.time())
    started = time.perf_counter()
    run_id = uuid.uuid4().hex
    random_seed = args.seed if args.seed is not None else secrets.randbits(63)
    data_mode = "public"
    batch_dir = Path(args.batch_dir) if args.batch_dir else (root / "workspace" / "batches" / run_id)
    if not batch_dir.is_absolute():
        batch_dir = root / batch_dir
    videos_dir = batch_dir / "videos"
    videos_dir.mkdir(parents=True, exist_ok=True)

    store = Store(root / "state.sqlite3")
    try:
        imported_feedback = store.import_feedback_file(output_path, now)
        preference_model = FeedbackPreferenceModel(store.state("feedback_preference_v1"))
        consumed_feedback = store.consume_feedback(preference_model)
        store.set_state("feedback_preference_v1", preference_model.dump(), now)

        print(
            f"[开始] 正在构建候选池（严格硬条件：24–96小时，{cfg.min_duration}–{cfg.max_duration}秒，播放量>{cfg.min_views_exclusive}）",
            flush=True,
        )
        videos, discovery_diagnostic = discover(
            now=now,
            target=max(args.skim_limit, args.analysis_limit),
            max_pages=max(1, args.candidate_pages),
            min_age_hours=cfg.min_age_hours,
            max_age_hours=cfg.max_age_hours,
            min_duration=cfg.min_duration,
            max_duration=cfg.max_duration,
            min_views=cfg.min_views_exclusive,
        )
        discovery_diagnostic["连接自检"] = args._connection_diagnostic
        request_errors = discovery_diagnostic.get("接口错误") or []
        if request_errors:
            print(
                f"[接口诊断] {discovery_diagnostic.get('接口请求数', 0)} 次请求中，{len(request_errors)} 次失败",
                flush=True,
            )
            for error in request_errors[:3]:
                print(
                    f"[接口错误] {error.get('入口', '')}：{error.get('错误', '')}；{error.get('详情', '')}",
                    flush=True,
                )
        if not videos:
            raise RuntimeError(discovery_failure_message(discovery_diagnostic))
        for video in videos:
            store.upsert_video(video, now)

        mixed_pool = stratified_random_pool(
            videos,
            min(max(args.skim_limit, args.analysis_limit), len(videos)),
            random.Random(random_seed),
        )
        analysis_queue = random_analysis_order(mixed_pool, preference_model, random_seed ^ 0x5A17)
        target_successes = min(args.analysis_limit, len(analysis_queue))
        print(
            f"[候选完成] 发现{len(videos)}条，随机混池{len(mixed_pool)}条；准备下载{target_successes}条完整视频供原生视频识别",
            flush=True,
        )

        downloaded: list[dict[str, Any]] = []
        failures: list[dict[str, Any]] = []
        timings: list[dict[str, Any]] = []
        next_index = 0

        def submit_next(executor: ThreadPoolExecutor, pending: dict[Any, dict[str, Any]]) -> bool:
            nonlocal next_index
            if next_index >= len(analysis_queue) or len(downloaded) >= target_successes:
                return False
            video = analysis_queue[next_index]
            next_index += 1
            print(
                f"[下载提交] {next_index}/{len(analysis_queue)} ({video['duration']}s) {video['title']}",
                flush=True,
            )
            pending[executor.submit(download_one, video, videos_dir)] = video
            return True

        with ThreadPoolExecutor(max_workers=2, thread_name_prefix="video-download") as executor:
            pending: dict[Any, dict[str, Any]] = {}
            while len(pending) < 2 and len(downloaded) + len(pending) < target_successes and submit_next(executor, pending):
                pass
            while pending and len(downloaded) < target_successes:
                done, _ = wait(tuple(pending), return_when=FIRST_COMPLETED)
                for future in done:
                    video = pending.pop(future)
                    try:
                        ready_video, diagnostic = future.result()
                        downloaded.append(ready_video)
                        timings.append(diagnostic)
                        size_mb = diagnostic["视频文件大小字节"] / (1024 * 1024)
                        print(
                            f"[下载完成] {len(downloaded)}/{target_successes} {ready_video['bvid']} "
                            f"({ready_video['duration']}s, {size_mb:.2f}MB) -> {ready_video['video_path']}",
                            flush=True,
                        )
                    except Exception as exc:
                        failures.append({
                            "视频BVID": video["bvid"],
                            "来源视频标题": video["title"],
                            "阶段": "视频下载",
                            "错误类型": type(exc).__name__,
                            "详情": str(exc)[:500],
                            "处理": "未重试，已跳过并从随机候选队列补位",
                        })
                        print(f"[下载跳过] {video['title']}：{type(exc).__name__}", flush=True)
                    while len(pending) < 2 and len(downloaded) + len(pending) < target_successes:
                        if not submit_next(executor, pending):
                            break

        if not downloaded:
            raise RuntimeError("未能成功下载任何符合条件（10-45秒）的视频，请检查失败诊断。")

        pool_counts = {
            name: sum(name in (video.get("pool_sources") or []) for video in mixed_pool)
            for name in ("热门视频", "AI生成与二次元", "原神")
        }
        window_start = now - cfg.max_age_hours * 3600
        window_end = now - cfg.min_age_hours * 3600
        manifest = {
            "运行ID": run_id,
            "运行时间": now,
            "采集耗时秒": round(time.perf_counter() - started, 3),
            "随机种子": random_seed,
            "时间窗口": {
                "起点": window_start,
                "终点": window_end,
                "规则": f"运行时刻前{cfg.max_age_hours}小时至前{cfg.min_age_hours}小时（共{cfg.max_age_hours - cfg.min_age_hours}小时）",
            },
            "候选池": ["热门视频", "AI生成与二次元", "原神"],
            "候选来源说明": "热门、真实分区榜、标签核验与相关推荐；不使用最新发布流或普通关键词搜索",
            "硬筛选规则": {
                "最小播放量": f">{cfg.min_views_exclusive}",
                "视频时长秒": f"{cfg.min_duration}-{cfg.max_duration}",
            },
            "数据模式": data_mode,
            "分析引擎": cfg.analysis_engine,
            "分析方式": "完整视频原生视听识别（不使用关键帧抽帧，不使用DeepSeek）",
            "适配框架": {
                "HyperFrames": HYPERFRAMES_REPO,
                "MiniMax_H3": MINIMAX_H3_REPO,
            },
            "批次目录": str(batch_dir.resolve()),
            "候选目标数": args.skim_limit,
            "发现合规候选数": len(videos),
            "随机混池候选数": len(mixed_pool),
            "随机混池各域数量": pool_counts,
            "待识别视频数": len(downloaded),
            "下载尝试数": next_index,
            "下载失败跳过数": len(failures),
            "反馈学习": {
                "本次从旧结果导入反馈数": imported_feedback,
                "本次用于拟合反馈数": consumed_feedback,
                "累计反馈数": preference_model.feedback_count,
                "说明": "仅使用用户反馈拟合偏好；不使用历史视频或模型评分训练，不做跨次去重。",
            },
            "候选采集诊断": discovery_diagnostic,
            "下载耗时": timings,
            "下载失败诊断": failures,
            "提示词规范": {
                "HyperFrames": HYPERFRAMES_GUIDE,
                "MiniMax_H3": MINIMAX_H3_GUIDE,
            },
            "videos": downloaded,
        }

        manifest_path = batch_dir / "manifest.json"
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

        latest_manifest_path = root / "workspace" / "latest_manifest.json"
        latest_manifest_path.parent.mkdir(parents=True, exist_ok=True)
        latest_manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

        template_path = batch_dir / "analyses_template.json"
        template_payload = {
            "运行ID": run_id,
            "说明": "请直接用 Agent 原生视频识别读取每个 video_path（完整 MP4 音画），填写分析与两份独立提示词产物后，运行 --finalize 写入 result.json 与 prompts/。",
            "analyses": [_build_template_entry(video) for video in downloaded],
        }
        template_path.write_text(json.dumps(template_payload, ensure_ascii=False, indent=2), encoding="utf-8")

        print(f"[批次就绪] manifest: {manifest_path}", flush=True)
        print(f"[批次就绪] template: {template_path}", flush=True)
        print(
            f"[下一步] 使用原生视频识别完成分析后运行: python run.py --finalize \"{batch_dir / 'analyses.json'}\" "
            f"--manifest \"{manifest_path}\" --output \"{output_path}\"",
            flush=True,
        )
        return 0
    finally:
        store.close()


def _load_analyses_list(path: Path) -> list[dict[str, Any]]:
    raw = json.loads(path.read_text(encoding="utf-8-sig"))
    if isinstance(raw, list):
        items = raw
    elif isinstance(raw, dict):
        if isinstance(raw.get("analyses"), list):
            items = raw["analyses"]
        elif isinstance(raw.get("results"), list):
            items = raw["results"]
        else:
            items = [
                {"视频BVID": key, **value}
                for key, value in raw.items()
                if isinstance(value, dict)
            ]
    else:
        raise ValueError("分析文件必须为 JSON 数组或包含 analyses 列表的对象")
    if not items or not all(isinstance(item, dict) for item in items):
        raise ValueError("分析文件中未找到有效的分析条目")
    return items


def _finalize_batch(args: argparse.Namespace, root: Path, cfg: Config) -> int:
    analyses_path = Path(args.finalize)
    if not analyses_path.is_absolute():
        analyses_path = root / analyses_path
    if not analyses_path.exists():
        raise FileNotFoundError(f"找不到分析结果文件: {analyses_path}")

    manifest_path = Path(args.manifest) if args.manifest else (root / "workspace" / "latest_manifest.json")
    if not manifest_path.is_absolute():
        manifest_path = root / manifest_path
    if not manifest_path.exists():
        raise FileNotFoundError(f"找不到批次 manifest 文件: {manifest_path}")

    output_path = Path(args.output)
    if not output_path.is_absolute():
        output_path = root / output_path

    manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
    manifest_videos = manifest.get("videos") or []
    videos_by_bvid = {str(v.get("bvid")): v for v in manifest_videos if v.get("bvid")}
    raw_analyses = _load_analyses_list(analyses_path)

    run_id = str(manifest.get("运行ID") or uuid.uuid4().hex)
    now = int(time.time())
    results: list[dict[str, Any]] = []
    for idx, raw_item in enumerate(raw_analyses):
        bvid = str(raw_item.get("视频BVID") or raw_item.get("bvid") or "").strip()
        video = videos_by_bvid.get(bvid)
        if video is None and idx < len(manifest_videos) and not bvid:
            video = manifest_videos[idx]
            bvid = str(video["bvid"])
        if video is None:
            raise ValueError(f"第 {idx + 1} 条分析的 BVID ({bvid!r}) 不在 manifest 中")

        normalized = normalize_result(
            raw_item,
            min_duration=cfg.min_duration,
            max_duration=cfg.max_duration,
        )
        normalized.update({
            "视频BVID": video["bvid"],
            "来源视频标题": video["title"],
            "来源视频链接": video["url"],
            "视频作者": video["author"],
            "作者UID": str(video["mid"]),
            "发布时间": video["pubdate"],
            "视频时长": video["duration"],
            "播放量": int((video.get("stat") or {}).get("view", 0) or 0),
            "候选池来源": video.get("pool_sources", []),
            "本地视频路径": video.get("video_path", ""),
            "用户偏好预测": video.get("用户偏好预测", 0.5),
            "用户反馈": {"评分": "", "是否认可": "", "备注": ""},
            "数据来源模式": manifest.get("数据模式", "public"),
        })
        results.append(normalized)

    prompt_artifacts = export_prompt_artifacts(results, root, run_id)

    store = Store(root / "state.sqlite3")
    try:
        for item in results:
            video = videos_by_bvid[item["视频BVID"]]
            store.upsert_video(video, now)
            store.save_analysis(item["视频BVID"], now, item)
    finally:
        store.close()

    if output_path.exists():
        try:
            old_payload = json.loads(output_path.read_text(encoding="utf-8-sig"))
            if isinstance(old_payload, dict) and old_payload.get("results"):
                history_dir = root / "history"
                history_dir.mkdir(exist_ok=True)
                backup = history_dir / (datetime.now().strftime("%Y%m%d-%H%M%S-%f") + ".json")
                backup.write_bytes(output_path.read_bytes())
        except Exception:
            pass

    payload = {
        "运行ID": run_id,
        "运行时间": manifest.get("运行时间", now),
        "完成时间": now,
        "采集耗时秒": manifest.get("采集耗时秒", 0),
        "随机种子": manifest.get("随机种子"),
        "时间窗口": manifest.get("时间窗口", {}),
        "候选池": manifest.get("候选池", ["热门视频", "AI生成与二次元", "原神"]),
        "候选来源说明": manifest.get("候选来源说明", ""),
        "硬筛选规则": manifest.get(
            "硬筛选规则",
            {"最小播放量": f">{cfg.min_views_exclusive}", "视频时长秒": f"{cfg.min_duration}-{cfg.max_duration}"},
        ),
        "数据模式": manifest.get("数据模式", "public"),
        "分析引擎": manifest.get("分析引擎", cfg.analysis_engine),
        "分析方式": manifest.get("分析方式", "完整视频原生视听识别（不使用关键帧抽帧）"),
        "适配框架": manifest.get(
            "适配框架",
            {"HyperFrames": HYPERFRAMES_REPO, "MiniMax_H3": MINIMAX_H3_REPO},
        ),
        "提示词产物目录": prompt_artifacts,
        "候选目标数": manifest.get("候选目标数", 0),
        "发现合规候选数": manifest.get("发现合规候选数", 0),
        "随机混池候选数": manifest.get("随机混池候选数", 0),
        "随机混池各域数量": manifest.get("随机混池各域数量", {}),
        "成功深度分析数": len(results),
        "分析尝试数": manifest.get("下载尝试数", len(results)),
        "失败跳过数": manifest.get("下载失败跳过数", 0),
        "反馈学习": manifest.get("反馈学习", {}),
        "候选采集诊断": manifest.get("候选采集诊断", {}),
        "下载耗时": manifest.get("下载耗时", []),
        "失败诊断": manifest.get("下载失败诊断", []),
        "results": results,
    }
    temp_path = output_path.parent / (".saving-" + output_path.name)
    temp_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    temp_path.replace(output_path)

    print(f"[完成] 已写入 {len(results)} 条原生视频识别结果 -> {output_path}", flush=True)
    print(f"[产物1 · HyperFrames] {root / prompt_artifacts['HyperFrames汇总文件']}", flush=True)
    print(f"[产物2 · MiniMax-H3]  {root / prompt_artifacts['MiniMax_H3汇总文件']}", flush=True)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="B站公开视频 AI 创意猎手（原生视频识别 + HyperFrames / MiniMax-H3 双提示词产物）")
    parser.add_argument("--output", default="result.json")
    parser.add_argument("--candidate-pages", type=int, default=10, help="每个分区入口最多扫描页数")
    parser.add_argument("--skim-limit", type=int, default=300, help="严格筛选后的目标混池数量")
    parser.add_argument(
        "--analysis-limit",
        "--deepseek-limit",
        "--luna-limit",
        dest="analysis_limit",
        type=int,
        default=8,
        help="下载供原生视频识别的视频数量",
    )
    parser.add_argument("--seed", type=int, default=None, help="可选随机种子；默认每次随机")
    parser.add_argument("--batch-dir", default="", help="可选批次工作目录，默认写入 workspace/batches/<run_id>")
    parser.add_argument("--finalize", default="", help="将原生视频识别生成的分析JSON校验并导出两份提示词产物与result.json")
    parser.add_argument("--manifest", default="", help="配合 --finalize 使用的批次 manifest.json 路径")
    parser.add_argument("--check-network", action="store_true", help="只检查B站直连，不调用AI、不修改结果")
    args = parser.parse_args()

    root = Path(__file__).resolve().parent

    if args.finalize:
        cfg = Config.load(root)
        return _finalize_batch(args, root, cfg)

    if not args.check_network:
        cfg = Config.load(root)

    print("[网络] 检查B站直连；忽略系统和环境变量代理，保持HTTPS证书校验", flush=True)
    connection_diagnostic = check_public_connection()
    if not connection_diagnostic["成功"]:
        for probe in connection_diagnostic["探测"]:
            print(f"[连接诊断] {probe['接口']}：{probe['错误']}；{probe['详情']}", flush=True)
        print("[网络错误] " + public_connection_failure_message(connection_diagnostic), flush=True)
        return 1
    print("[网络] B站公开接口直连检查通过", flush=True)
    if args.check_network:
        return 0

    args._connection_diagnostic = connection_diagnostic
    return _collect_batch(args, root, cfg)


if __name__ == "__main__":
    raise SystemExit(main())
