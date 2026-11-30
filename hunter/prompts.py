from __future__ import annotations

import re
import shutil
from pathlib import Path
from typing import Any

HYPERFRAMES_REPO = "https://github.com/heygen-com/hyperframes"
MINIMAX_H3_REPO = "https://github.com/MiniMax-AI/MiniMax-H3"

ALLOWED_H3_MODES = ("T2VA", "I2VA", "FL2VA", "L2VA", "Ref2VA")
ALLOWED_HF_ROUTES = ("/hyperframes", "/slideshow")

REQUIRED_ANALYSIS_FIELDS = [
    "创意名称",
    "推荐理由",
    "关键时间戳",
    "视频核心内容",
    "视听与节奏拆解",
    "值得学习的部分",
    "创意说明",
    "与历史创意的关系",
    "新增创意或知识",
    "原创改造要求",
    "禁止直接复制的元素",
    "HyperFrames提示词产物",
    "MiniMax_H3提示词产物",
    "内容理解置信度",
    "创意有效性置信度",
    "AI制作可用性",
    "版权与模仿风险",
]

HYPERFRAMES_GUIDE: dict[str, Any] = {
    "repo": HYPERFRAMES_REPO,
    "purpose": "将原创视频创意转写为可直接交给 HyperFrames（HTML/CSS/GSAP/Three.js 确定性渲染框架）执行的完整提示词，不在本机安装或运行 HyperFrames。",
    "skeleton": [
        "[route] /hyperframes 或 /slideshow",
        "[spec] 目标时长（10-45秒）、分辨率（1920x1080 或 1080x1920）与帧率（30fps），以及核心配色（Hex）、字体和画面基调",
        "[beats] 按时间轴分段（Beat 1 (0-Xs): ...），明确每个节点的动作、运镜/动效、停顿（hold）和入场重叠",
        "[copy] 画面中精确出现的全部原创文案，用英文双引号包裹，换行用 / 分隔（严禁复制原视频版权文案）",
        "[technique] 指定适配的 HyperFrames registry block 或前端渲染技法（如 kinetic typography、code-typing、data-chart、vfx-shatter、captions-overlay、Three.js seek-driven 动画、音频混音 dB 要求）",
        "[negatives] 明确排除项，堵住常见漏洞（如 No narration / No audio / No unlicensed IP / No external network fetches / No unseeded randomness）",
    ],
}

MINIMAX_H3_GUIDE: dict[str, Any] = {
    "repo": MINIMAX_H3_REPO,
    "skill": "h3-prompt-writing",
    "purpose": "将原创视频创意转写为严格符合 MiniMax-H3 官方 Context-IR 规范（references/base-en.txt / ref-en.txt）的音画同步提示词，不在本机安装或运行 MiniMax-H3。",
    "default_mode": "T2VA",
    "rules": [
        "默认输出可直接使用的 T2VA 三段式结构，字段名与顺序必须严格为：integrated_multimodal_description、overall_soundscape、non_diegetic_music。",
        "描述正文使用自然流畅的英文；角色对白、歌词与画面中可见文字严格保留原语言（如中文），不翻译。",
        "integrated_multimodal_description 以 [Shot 1] 开头且不加时间戳，首句先声明整体视觉风格与初始构图；后续切镜依次使用 [Shot 2] At MM:SS.mmm, the camera cuts to ...，时间严格递增且小于目标视频时长（10-45秒）。",
        "运镜按官方三维语法自然写入句子：Motion Type（如 Push In / Pull Out / Tracking Shot / Pan Left / Arc Shot / Static Shot）+ Amplitude（with small/large amplitude）+ Speed（at slow/fast speed）。",
        "有发声的角色使用稳定编号如 (S1)、(S2) 放在 <d> 标签之外，台词严格用 <d>[Chinese] ...</d> 或 <d>[English] ...</d> 包裹；画面可见文字用英文双引号 \"...\" 包裹。",
        "overall_soundscape 用 1-4 句英文写环境音、物理动作音效与非语言人声（静音才写 N/A），禁止混入配乐。",
        "non_diegetic_music 用 1-3 句英文写仅观众可听见的背景配乐/乐器编排与节奏变化（无配乐写 N/A）。",
    ],
}

_SHOT_HEADER_RE = re.compile(r"\[Shot\s+(\d+)\]")
_SHOT_CUT_RE = re.compile(r"\[Shot\s+(\d+)\]\s+At\s+(\d{2}):(\d{2})\.(\d{3}),")


class PromptValidationError(ValueError):
    """Raised when a HyperFrames or MiniMax-H3 prompt artifact fails schema validation."""


def _parse_mmss_ms(minutes: str, seconds: str, millis: str) -> float:
    return int(minutes) * 60 + int(seconds) + int(millis) / 1000.0


def _coerce_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, list):
        return "\n".join(str(item).strip() for item in value if str(item).strip())
    return str(value).strip()


def _normalize_beats(beats: Any) -> list[str]:
    if isinstance(beats, list):
        items: list[str] = []
        for idx, item in enumerate(beats, start=1):
            if isinstance(item, dict):
                label = str(item.get("label") or item.get("beat") or f"Beat {idx}").strip()
                time_range = str(item.get("time") or item.get("timestamp") or "").strip()
                desc = str(item.get("description") or item.get("action") or "").strip()
                prefix = f"{label} ({time_range})" if time_range and "(" not in label else label
                line = f"{prefix}: {desc}" if desc else prefix
                items.append(line.strip())
            else:
                text = str(item).strip()
                if text:
                    items.append(text)
        return items
    text = _coerce_text(beats)
    if not text:
        return []
    return [line.lstrip("-• ").strip() for line in text.splitlines() if line.strip()]


def render_hyperframes_prompt(artifact: dict[str, Any]) -> str:
    """Render a structured HyperFrames artifact into the official skeleton prompt."""
    route = str(artifact.get("route") or "/hyperframes").strip()
    spec = _coerce_text(artifact.get("spec"))
    beats = _normalize_beats(artifact.get("beats"))
    copy_text = _coerce_text(artifact.get("copy"))
    technique = _coerce_text(artifact.get("technique"))
    negatives = _coerce_text(artifact.get("negatives"))

    lines = [
        f"[route] {route}",
        f"[spec] {spec}",
        "[beats]",
    ]
    for beat in beats:
        lines.append(f"- {beat}")
    lines.extend([
        f"[copy] {copy_text}",
        f"[technique] {technique}",
        f"[negatives] {negatives}",
    ])
    return "\n".join(lines).strip()


def validate_hyperframes_artifact(
    artifact: Any,
    *,
    min_duration: int = 10,
    max_duration: int = 45,
) -> dict[str, Any]:
    if not isinstance(artifact, dict):
        raise PromptValidationError("HyperFrames提示词产物必须为JSON对象")

    route = str(artifact.get("route") or "/hyperframes").strip()
    if route not in ALLOWED_HF_ROUTES:
        raise PromptValidationError(f"HyperFrames route 必须为 {ALLOWED_HF_ROUTES} 之一，收到: {route!r}")

    spec = _coerce_text(artifact.get("spec"))
    beats = _normalize_beats(artifact.get("beats"))
    copy_text = _coerce_text(artifact.get("copy"))
    technique = _coerce_text(artifact.get("technique"))
    negatives = _coerce_text(artifact.get("negatives"))

    if not spec:
        raise PromptValidationError("HyperFrames 缺少 spec（需包含时长、分辨率、帧率与视觉风格）")
    if not beats:
        raise PromptValidationError("HyperFrames 缺少 beats 时间轴分段")
    if not any("beat 1" in b.lower() for b in beats):
        raise PromptValidationError("HyperFrames beats 至少需包含 Beat 1 时间段说明")
    if not copy_text:
        raise PromptValidationError("HyperFrames 缺少 copy（精确屏显文案或显式无文案说明）")
    if not technique:
        raise PromptValidationError("HyperFrames 缺少 technique（需指明适配的动效/registry技法）")
    if not negatives:
        raise PromptValidationError("HyperFrames 缺少 negatives（需明确排除项）")

    target_duration = artifact.get("target_duration_seconds")
    if target_duration is not None:
        try:
            dur = float(target_duration)
        except (TypeError, ValueError) as exc:
            raise PromptValidationError("HyperFrames target_duration_seconds 必须为数字") from exc
        if not (min_duration <= dur <= max_duration):
            raise PromptValidationError(
                f"HyperFrames target_duration_seconds={dur} 超出允许时长范围 {min_duration}-{max_duration} 秒"
            )
    else:
        dur = None

    normalized = {
        "framework": "heygen-com/hyperframes",
        "repo": HYPERFRAMES_REPO,
        "route": route,
        "target_duration_seconds": dur,
        "resolution": str(artifact.get("resolution") or "1920x1080").strip(),
        "fps": int(artifact.get("fps") or 30),
        "spec": spec,
        "beats": beats,
        "copy": copy_text,
        "technique": technique,
        "negatives": negatives,
    }
    raw_prompt = _coerce_text(artifact.get("prompt"))
    if raw_prompt and all(tag in raw_prompt for tag in ("[route]", "[spec]", "[beats]", "[copy]", "[technique]", "[negatives]")):
        normalized["prompt"] = raw_prompt
    else:
        normalized["prompt"] = render_hyperframes_prompt(normalized)
    if artifact.get("notes"):
        normalized["notes"] = _coerce_text(artifact.get("notes"))
    if artifact.get("artifact_file"):
        normalized["artifact_file"] = str(artifact["artifact_file"])
    return normalized


def render_minimax_h3_prompt(artifact: dict[str, Any]) -> str:
    """Render a structured MiniMax-H3 artifact in exact official Context-IR section order."""
    mode = str(artifact.get("mode") or "T2VA").strip()
    if mode == "Ref2VA":
        sections = (
            "subject_definitions",
            "summary",
            "retention_analysis",
            "detailed_description",
            "overall_soundscape",
            "non_diegetic_music",
        )
        return "\n\n".join(f"{name}: {_coerce_text(artifact.get(name))}" for name in sections).strip()

    parts: list[str] = []
    alignment = _coerce_text(artifact.get("alignment_instruction"))
    if mode in ("I2VA", "FL2VA", "L2VA") and alignment:
        parts.append(alignment)
    parts.append(f"integrated_multimodal_description: {_coerce_text(artifact.get('integrated_multimodal_description'))}")
    parts.append(f"overall_soundscape: {_coerce_text(artifact.get('overall_soundscape'))}")
    parts.append(f"non_diegetic_music: {_coerce_text(artifact.get('non_diegetic_music'))}")
    return "\n\n".join(parts).strip()


def validate_minimax_h3_artifact(
    artifact: Any,
    *,
    min_duration: int = 10,
    max_duration: int = 45,
) -> dict[str, Any]:
    if not isinstance(artifact, dict):
        raise PromptValidationError("MiniMax_H3提示词产物必须为JSON对象")

    mode = str(artifact.get("mode") or "T2VA").strip()
    if mode not in ALLOWED_H3_MODES:
        raise PromptValidationError(f"MiniMax-H3 mode 必须为 {ALLOWED_H3_MODES} 之一，收到: {mode!r}")

    target_duration = artifact.get("target_duration_seconds")
    if target_duration is not None:
        try:
            dur = float(target_duration)
        except (TypeError, ValueError) as exc:
            raise PromptValidationError("MiniMax-H3 target_duration_seconds 必须为数字") from exc
        if not (min_duration <= dur <= max_duration):
            raise PromptValidationError(
                f"MiniMax-H3 target_duration_seconds={dur} 超出允许时长范围 {min_duration}-{max_duration} 秒"
            )
    else:
        dur = None

    soundscape = _coerce_text(artifact.get("overall_soundscape"))
    music = _coerce_text(artifact.get("non_diegetic_music"))
    if not soundscape:
        raise PromptValidationError("MiniMax-H3 缺少 overall_soundscape（静音请明确填 N/A）")
    if not music:
        raise PromptValidationError("MiniMax-H3 缺少 non_diegetic_music（无配乐请明确填 N/A）")

    if mode == "Ref2VA":
        required_ref = ("subject_definitions", "summary", "retention_analysis", "detailed_description")
        for key in required_ref:
            if not _coerce_text(artifact.get(key)):
                raise PromptValidationError(f"MiniMax-H3 Ref2VA 缺少字段: {key}")
        timeline_text = _coerce_text(artifact.get("detailed_description"))
    else:
        timeline_text = _coerce_text(artifact.get("integrated_multimodal_description"))
        if not timeline_text:
            raise PromptValidationError("MiniMax-H3 缺少 integrated_multimodal_description")
        if mode in ("I2VA", "FL2VA", "L2VA") and not _coerce_text(artifact.get("alignment_instruction")):
            raise PromptValidationError(f"MiniMax-H3 {mode} 模式必须提供 alignment_instruction")

    if not timeline_text.startswith("[Shot 1]"):
        raise PromptValidationError("MiniMax-H3 分镜正文必须以 [Shot 1] 开头")
    if re.match(r"^\[Shot\s+1\]\s+At\s+\d{2}:\d{2}\.\d{3}", timeline_text):
        raise PromptValidationError("MiniMax-H3 的 [Shot 1] 按官方规范不得带时间戳")

    shot_numbers = [int(m.group(1)) for m in _SHOT_HEADER_RE.finditer(timeline_text)]
    expected_numbers = list(range(1, len(shot_numbers) + 1))
    if shot_numbers != expected_numbers:
        raise PromptValidationError(f"MiniMax-H3 镜头编号必须连续递增，当前为: {shot_numbers}")

    cut_matches = list(_SHOT_CUT_RE.finditer(timeline_text))
    if len(shot_numbers) > 1 and len(cut_matches) != len(shot_numbers) - 1:
        raise PromptValidationError(
            "MiniMax-H3 从 [Shot 2] 起的每个切镜都必须使用 `[Shot N] At MM:SS.mmm,` 格式"
        )
    prev_sec = 0.0
    upper_bound = dur if dur is not None else float(max_duration)
    for match in cut_matches:
        shot_idx = int(match.group(1))
        sec = _parse_mmss_ms(match.group(2), match.group(3), match.group(4))
        if sec <= prev_sec:
            raise PromptValidationError(
                f"MiniMax-H3 [Shot {shot_idx}] 时间戳 {sec:.3f}s 未严格大于上一镜头 {prev_sec:.3f}s"
            )
        if sec >= upper_bound:
            raise PromptValidationError(
                f"MiniMax-H3 [Shot {shot_idx}] 时间戳 {sec:.3f}s 必须小于目标时长 {upper_bound:.2f}s"
            )
        prev_sec = sec

    normalized: dict[str, Any] = {
        "framework": "MiniMax-AI/MiniMax-H3",
        "repo": MINIMAX_H3_REPO,
        "mode": mode,
        "target_duration_seconds": dur,
    }
    if mode == "Ref2VA":
        for key in ("subject_definitions", "summary", "retention_analysis", "detailed_description"):
            normalized[key] = _coerce_text(artifact.get(key))
    else:
        if artifact.get("alignment_instruction"):
            normalized["alignment_instruction"] = _coerce_text(artifact.get("alignment_instruction"))
        normalized["integrated_multimodal_description"] = timeline_text
    normalized["overall_soundscape"] = soundscape
    normalized["non_diegetic_music"] = music
    normalized["prompt"] = render_minimax_h3_prompt(normalized)
    if artifact.get("notes"):
        normalized["notes"] = _coerce_text(artifact.get("notes"))
    if artifact.get("artifact_file"):
        normalized["artifact_file"] = str(artifact["artifact_file"])
    return normalized


def export_prompt_artifacts(
    results: list[dict[str, Any]],
    project_root: Path,
    run_id: str,
) -> dict[str, str]:
    """Write two completely separated prompt artifact sets (HyperFrames vs MiniMax-H3)."""
    prompts_root = project_root / "prompts"
    run_root = prompts_root / run_id
    hf_dir = run_root / "hyperframes"
    h3_dir = run_root / "minimax_h3"
    hf_dir.mkdir(parents=True, exist_ok=True)
    h3_dir.mkdir(parents=True, exist_ok=True)

    hf_combined_blocks: list[str] = [
        f"# HyperFrames 提示词产物汇总（运行ID: {run_id}）",
        f"- 适配框架: {HYPERFRAMES_REPO}",
        "- 说明: 每条提示词均为原创改造后的独立 HyperFrames 制作指令，可直接复制给安装了 HyperFrames skill 的 Agent 或 HyperFrames Studio。",
        "",
    ]
    h3_combined_blocks: list[str] = [
        f"# MiniMax-H3 提示词产物汇总（运行ID: {run_id}）",
        f"# 适配框架: {MINIMAX_H3_REPO} (h3-prompt-writing)",
        "# 说明: 每条提示词均按官方 Context-IR 三段式规范输出，可直接复制到 MiniMax-H3 平台/推理入口使用。",
        "",
    ]

    for idx, item in enumerate(results, start=1):
        bvid = str(item.get("视频BVID") or f"item_{idx}")
        title = str(item.get("来源视频标题") or "")
        idea = str(item.get("创意名称") or "未命名创意")
        source_url = str(item.get("来源视频链接") or "")

        hf = item["HyperFrames提示词产物"]
        h3 = item["MiniMax_H3提示词产物"]

        hf_file = hf_dir / f"{idx:02d}_{bvid}_hyperframes.md"
        hf_content = "\n".join([
            f"# {idea}",
            f"- 参考来源: {title} ({bvid}) {source_url}",
            f"- 适配框架: {HYPERFRAMES_REPO}",
            f"- 规格: {hf.get('resolution', '1920x1080')} @ {hf.get('fps', 30)}fps | 目标时长: {hf.get('target_duration_seconds')}s",
            "",
            "```text",
            hf["prompt"],
            "```",
            "",
        ])
        hf_file.write_text(hf_content, encoding="utf-8")
        hf["artifact_file"] = hf_file.relative_to(project_root).as_posix()

        hf_combined_blocks.extend([
            f"## {idx}. {idea}（参考: {bvid}）",
            f"- 独立文件: `{hf['artifact_file']}`",
            "",
            "```text",
            hf["prompt"],
            "```",
            "",
        ])

        h3_file = h3_dir / f"{idx:02d}_{bvid}_minimax_h3.txt"
        h3_file.write_text(h3["prompt"].rstrip() + "\n", encoding="utf-8")
        h3["artifact_file"] = h3_file.relative_to(project_root).as_posix()

        h3_combined_blocks.extend([
            f"================================================================",
            f"[{idx}] {idea} | Ref: {bvid} | Mode: {h3.get('mode', 'T2VA')} | Duration: {h3.get('target_duration_seconds')}s",
            f"File: {h3['artifact_file']}",
            f"================================================================",
            h3["prompt"],
            "",
        ])

    hf_all = run_root / "hyperframes_all.md"
    h3_all = run_root / "minimax_h3_all.txt"
    hf_all.write_text("\n".join(hf_combined_blocks).rstrip() + "\n", encoding="utf-8")
    h3_all.write_text("\n".join(h3_combined_blocks).rstrip() + "\n", encoding="utf-8")

    latest_root = prompts_root / "latest"
    if latest_root.exists():
        shutil.rmtree(latest_root)
    shutil.copytree(run_root, latest_root)

    return {
        "本次目录": run_root.relative_to(project_root).as_posix(),
        "HyperFrames目录": hf_dir.relative_to(project_root).as_posix(),
        "HyperFrames汇总文件": hf_all.relative_to(project_root).as_posix(),
        "MiniMax_H3目录": h3_dir.relative_to(project_root).as_posix(),
        "MiniMax_H3汇总文件": h3_all.relative_to(project_root).as_posix(),
        "最新HyperFrames汇总": (latest_root / "hyperframes_all.md").relative_to(project_root).as_posix(),
        "最新MiniMax_H3汇总": (latest_root / "minimax_h3_all.txt").relative_to(project_root).as_posix(),
    }
