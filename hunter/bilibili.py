from __future__ import annotations

import html
import re
import socket
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

import requests


API = "https://api.bilibili.com"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/128.0.0.0 Safari/537.36",
    "Referer": "https://www.bilibili.com/",
    "Accept-Language": "zh-CN,zh;q=0.9",
}
ANIME_RIDS = (1, 24, 25, 27, 47, 210, 253)
AI_TECH_RIDS = (188, 230, 231)
GAME_RIDS = (4, 17, 65, 171, 172)
GENSHIN_SEEDS = ("BV1jj8Q6EEVy",)
AI_MARKERS = ("AI创作", "AI生成", "AIGC", "人工智能", "文生视频", "图生视频", "生成式AI", "AI动画")
ANIME_MARKERS = AI_MARKERS + (
    "二次元", "MMD", "手书", "AMV", "MAD", "动画",
)
TAG_DOMAINS = {
    "AI生成与二次元": (14875140, 7429645, 23093378, 12623367, 1907, 1126, 608, 391),
    "原神": (7945544,),
}
GENSHIN_MARKERS = (
    "原神", "提瓦特", "旅行者", "派蒙", "米哈游", "空月之歌", "纳塔", "枫丹", "须弥",
    "稻妻", "蒙德", "璃月", "至冬", "愚人众", "神里", "胡桃", "钟离", "雷电将军",
)


class BilibiliRequestError(RuntimeError):
    pass


def discovery_failure_message(diagnostics: dict[str, Any]) -> str:
    """Do not describe failed API requests as a lack of eligible content."""
    errors = diagnostics.get("接口错误") or []
    total = diagnostics.get("接口请求数", 0)
    if total and len(errors) >= total:
        kinds = {item.get("错误") for item in errors}
        if kinds == {"SSLError"}:
            return "B站接口 HTTPS/TLS 连接失败，未能读取视频数据。本程序的B站请求已绕过系统和环境变量代理；若关闭代理后仍失败，请检查TUN模式、DNS缓存或当前网络。本次尚未进入 AI 分析。"
        if kinds <= {"ConnectionError", "ProxyError", "ConnectTimeout", "ReadTimeout", "Timeout"}:
            return "B站接口直连网络请求全部失败；请检查TUN模式、DNS缓存或当前网络。本次尚未进入 AI 分析。"
        first = errors[0]
        return f"B站接口请求全部失败：{first.get('错误', '未知错误')}，{first.get('详情', '')}"
    if errors:
        return f"本次有 {len(errors)}/{total} 次B站接口请求失败，其余返回数据中未发现符合条件的视频；请先查看接口错误。"
    duration_label = str(diagnostics.get("时长范围秒") or "10-45")
    return f"B站接口返回正常，但未发现同时满足发布时间24–96小时、时长{duration_label}秒、播放量大于10万的视频。"


def public_session() -> requests.Session:
    session = requests.Session()
    # Bilibili stays direct even when ChatGPT/DeepSeek needs the system proxy.
    # Clearing session.proxies alone does not disable Requests' proxy discovery.
    session.trust_env = False
    session.headers.update(HEADERS)
    return session


def check_public_connection() -> dict[str, Any]:
    """Probe public API access without credentials, model calls or local writes."""
    diagnostic: dict[str, Any] = {"模式": "B站直连（忽略系统和环境变量代理）", "成功": False, "探测": []}
    probes = (
        ("/x/web-interface/popular", {"pn": 1, "ps": 1}),
        ("/x/web-interface/ranking/v2", {"rid": 1, "type": "all"}),
    )
    for path, params in probes:
        try:
            with public_session() as session:
                _json(session.get(API + path, params=params, timeout=(5, 8)))
            diagnostic["探测"].append({"接口": path, "成功": True})
            diagnostic["成功"] = True
            return diagnostic
        except Exception as exc:
            diagnostic["探测"].append({
                "接口": path, "成功": False, "错误": type(exc).__name__, "详情": str(exc)[:500],
            })
    try:
        diagnostic["域名解析地址"] = sorted({
            item[4][0] for item in socket.getaddrinfo("api.bilibili.com", 443, type=socket.SOCK_STREAM)
        })
    except OSError as exc:
        diagnostic["DNS错误"] = str(exc)[:240]
    return diagnostic


def public_connection_failure_message(diagnostic: dict[str, Any]) -> str:
    probes = diagnostic.get("探测") or []
    message = discovery_failure_message({"接口请求数": len(probes), "接口错误": probes})
    addresses = diagnostic.get("域名解析地址") or []
    if addresses:
        message += " 当前域名解析地址：" + ", ".join(addresses) + "。"
    if diagnostic.get("DNS错误"):
        message += " DNS解析失败：" + diagnostic["DNS错误"]
    return message


def _safe_int(value: Any) -> int:
    try:
        return int(float(str(value).replace(",", "")))
    except (TypeError, ValueError):
        return 0


def _json(resp: requests.Response) -> dict[str, Any]:
    resp.raise_for_status()
    data = resp.json()
    if data.get("code") not in (0, None):
        raise BilibiliRequestError(f"code={data.get('code')} message={data.get('message')}")
    return data


def _parse_duration(value: Any) -> int:
    if isinstance(value, (int, float)):
        return int(value)
    parts = [int(x) for x in str(value or "0:0").split(":")]
    if len(parts) == 2:
        return parts[0] * 60 + parts[1]
    if len(parts) == 3:
        return parts[0] * 3600 + parts[1] * 60 + parts[2]
    return 0


def _normalize(item: dict[str, Any], now: int, source: str) -> dict[str, Any] | None:
    bvid = item.get("bvid") or item.get("bvids")
    pubdate = _safe_int(item.get("pubdate") or item.get("created"))
    duration = _parse_duration(item.get("duration"))
    if not bvid or not pubdate or not duration:
        return None
    owner = item.get("owner") or {}
    stat = item.get("stat") or {}
    title = html.unescape(re.sub(r"<[^>]+>", "", str(item.get("title", "")))).strip()
    return {
        "bvid": str(bvid),
        "aid": _safe_int(item.get("aid")),
        "title": title,
        "description": str(item.get("desc") or item.get("description") or ""),
        "author": owner.get("name") or item.get("author") or "",
        "mid": _safe_int(owner.get("mid") or item.get("mid")),
        "pubdate": pubdate,
        "duration": duration,
        "region": _safe_int(item.get("tid") or item.get("rid") or item.get("typeid")),
        "region_name": str(item.get("tname") or item.get("typename") or ""),
        "stat": {
            "view": _safe_int(stat.get("view") or item.get("play") or item.get("view")),
            "like": _safe_int(stat.get("like") or item.get("like")),
            "coin": _safe_int(stat.get("coin") or item.get("coin") or item.get("coins")),
            "favorite": _safe_int(stat.get("favorite") or item.get("favorites")),
            "reply": _safe_int(stat.get("reply") or item.get("review")),
            "share": _safe_int(stat.get("share") or item.get("share")),
        },
        "pool_sources": [source],
        "url": f"https://www.bilibili.com/video/{bvid}",
        "seen_at": now,
    }


def _eligible(video: dict[str, Any], window_start: int, window_end: int, min_duration: int, max_duration: int, min_views: int) -> bool:
    return (
        window_start < int(video["pubdate"]) <= window_end
        and min_duration <= int(video["duration"]) <= max_duration
        and int((video.get("stat") or {}).get("view", 0) or 0) > min_views
    )


def _items(path: str, params: dict[str, Any]) -> list[dict[str, Any]]:
    with public_session() as session:
        data: Any = _json(session.get(API + path, params=params, timeout=(8, 20))).get("data") or {}
    if isinstance(data, list):
        return data
    for key in ("item", "archives", "result", "list"):
        if isinstance(data.get(key), list):
            return data[key]
    return []


def _merge(target: dict[str, dict[str, Any]], video: dict[str, Any]) -> bool:
    old = target.get(video["bvid"])
    if old:
        for source in video.get("pool_sources") or []:
            if source not in old["pool_sources"]:
                old["pool_sources"].append(source)
        if video["stat"]["view"] > old["stat"]["view"]:
            old["stat"] = video["stat"]
        return False
    target[video["bvid"]] = video
    return True


def _tags(bvid: str) -> list[str]:
    return [
        str(item.get("tag_name") or "")
        for item in _items("/x/tag/archive/tags", {"bvid": bvid})
    ]


def _contains_any(text: str, markers: tuple[str, ...]) -> bool:
    folded = text.casefold()
    return any(marker.casefold() in folded for marker in markers)


def discover(
    now: int,
    target: int,
    max_pages: int,
    min_age_hours: int,
    max_age_hours: int,
    min_duration: int,
    max_duration: int,
    min_views: int,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Target-driven discovery from real Bilibili sections, tags and related videos."""
    window_start = now - max_age_hours * 3600
    window_end = now - min_age_hours * 3600
    merged: dict[str, dict[str, Any]] = {}
    diagnostics: dict[str, Any] = {
        "目标候选数": target,
        "最大扫描页数": max_pages,
        "接口请求数": 0,
        "接口错误": [],
        "入口新增合规数": {},
        "说明": "AI生成与二次元来自动画/科技真实分区榜；原神来自游戏分区榜及标签核验；两个重点域均使用经再次核验的相关推荐；未使用最新发布流或普通关键词搜索。",
    }

    scan_candidates: list[tuple[dict[str, Any], str]] = []

    def add_items(items: list[dict[str, Any]], source: str, classifier: str = "direct") -> list[dict[str, Any]]:
        added_videos: list[dict[str, Any]] = []
        for item in items:
            video = _normalize(item, now, source)
            if not video or not _eligible(video, window_start, window_end, min_duration, max_duration, min_views):
                continue
            text = " ".join((video["title"], video.get("description", ""), video.get("region_name", "")))
            if classifier == "ai" and not _contains_any(text, AI_MARKERS):
                scan_candidates.append((video, source))
                continue
            if classifier == "genshin" and not _contains_any(text, GENSHIN_MARKERS):
                scan_candidates.append((video, source))
                continue
            if _merge(merged, video):
                added_videos.append(video)
                diagnostics["入口新增合规数"][source] = diagnostics["入口新增合规数"].get(source, 0) + 1
        return added_videos

    # Popular is paginated. True section rankings are fetched once per RID; no latest-publish feed is used.
    section_jobs: list[tuple[str, str, dict[str, Any], str]] = []
    section_jobs += [
        ("AI生成与二次元", "/x/web-interface/ranking/v2", {"rid": rid, "type": "all"}, "direct")
        for rid in ANIME_RIDS
    ]
    section_jobs += [
        ("AI生成与二次元", "/x/web-interface/ranking/v2", {"rid": rid, "type": "all"}, "ai")
        for rid in AI_TECH_RIDS
    ]
    section_jobs += [
        ("原神", "/x/web-interface/ranking/v2", {"rid": rid, "type": "all"}, "genshin")
        for rid in GAME_RIDS
    ]
    with ThreadPoolExecutor(max_workers=6) as executor:
        future_map = {
            executor.submit(_items, path, params): (source, path, params, classifier)
            for source, path, params, classifier in section_jobs
        }
        for future in as_completed(future_map):
            source, path, params, classifier = future_map[future]
            diagnostics["接口请求数"] += 1
            try:
                add_items(future.result(), source, classifier)
            except Exception as exc:
                diagnostics["接口错误"].append({
                    "入口": source + "分区榜", "接口": path, "参数": params,
                    "错误": type(exc).__name__, "详情": str(exc)[:240],
                })

    for page in range(1, max_pages + 1):
        diagnostics["接口请求数"] += 1
        try:
            add_items(
                _items("/x/web-interface/popular", {"pn": page, "ps": 50}),
                "热门视频", "direct",
            )
        except Exception as exc:
            diagnostics["接口错误"].append({
                "入口": "热门视频", "接口": "/x/web-interface/popular",
                "参数": {"pn": page, "ps": 50}, "错误": type(exc).__name__, "详情": str(exc)[:240],
            })
        counts = {
            name: sum(name in (v.get("pool_sources") or []) for v in merged.values())
            for name in ("热门视频", "AI生成与二次元", "原神")
        }
        print(f"[候选] 热门第{page}/{max_pages}页：唯一合规{len(merged)}条；热门{counts['热门视频']}，AI/二次元{counts['AI生成与二次元']}，原神{counts['原神']}", flush=True)
        if len(merged) >= target and all(counts[name] > 0 for name in counts):
            diagnostics["实际扫描页数"] = page
            break
    else:
        diagnostics["实际扫描页数"] = max_pages
    # Official tag feeds are recall sources, but every candidate is verified against its own official tags.
    tag_jobs: list[tuple[str, int, int]] = []
    for domain, tag_ids in TAG_DOMAINS.items():
        for tag_id in tag_ids:
            for page in range(1, min(max_pages, 5) + 1):
                tag_jobs.append((domain, tag_id, page))
    with ThreadPoolExecutor(max_workers=6) as executor:
        future_map = {
            executor.submit(_items, "/x/web-interface/tag/top", {"tid": tag_id, "pn": page, "ps": 50}): (domain, tag_id, page)
            for domain, tag_id, page in tag_jobs
        }
        for future in as_completed(future_map):
            domain, tag_id, page = future_map[future]
            diagnostics["接口请求数"] += 1
            try:
                for item in future.result():
                    video = _normalize(item, now, domain)
                    if video and _eligible(video, window_start, window_end, min_duration, max_duration, min_views):
                        scan_candidates.append((video, domain))
            except Exception as exc:
                diagnostics["接口错误"].append({"入口": domain + "官方标签页", "标签ID": tag_id, "页": page, "错误": type(exc).__name__, "详情": str(exc)[:240]})
    # Confirm official tags for already-fetched eligible section candidates.
    unique_scan = {video["bvid"]: (video, domain) for video, domain in scan_candidates}
    with ThreadPoolExecutor(max_workers=6) as executor:
        futures = {executor.submit(_tags, bvid): pair for bvid, pair in unique_scan.items()}
        for future in as_completed(futures):
            diagnostics["接口请求数"] += 1
            video, domain = futures[future]
            try:
                tags = future.result()
            except Exception as exc:
                diagnostics["接口错误"].append({"入口": domain + "标签核验", "视频BVID": video["bvid"], "错误": type(exc).__name__, "详情": str(exc)[:240]})
                continue
            markers = GENSHIN_MARKERS if domain == "原神" else ANIME_MARKERS
            if _contains_any(" ".join(tags), markers):
                video["matched_tags"] = tags
                if _merge(merged, video):
                    diagnostics["入口新增合规数"][domain] = diagnostics["入口新增合规数"].get(domain, 0) + 1
    def expand_related(domain: str, seeds: list[str], markers: tuple[str, ...]) -> None:
        """Walk two related-video layers, accepting only independently verified domain matches."""
        related_frontier = list(dict.fromkeys(seeds))
        for depth in range(2):
            if not related_frontier:
                break
            next_frontier: list[str] = []
            with ThreadPoolExecutor(max_workers=6) as executor:
                future_map = {
                    executor.submit(_items, "/x/web-interface/archive/related", {"bvid": bvid}): bvid
                    for bvid in related_frontier[:24]
                }
                for future in as_completed(future_map):
                    seed_bvid = future_map[future]
                    diagnostics["接口请求数"] += 1
                    try:
                        related_items = future.result()
                    except Exception as exc:
                        diagnostics["接口错误"].append({
                            "入口": domain + "相关推荐", "层级": depth + 1,
                            "种子BVID": seed_bvid, "错误": type(exc).__name__, "详情": str(exc)[:240],
                        })
                        continue
                    for item in related_items:
                        video = _normalize(item, now, domain)
                        if not video or not _eligible(video, window_start, window_end, min_duration, max_duration, min_views):
                            continue
                        text = " ".join((video["title"], video.get("description", ""), video.get("region_name", "")))
                        if not _contains_any(text, markers):
                            try:
                                tags = _tags(video["bvid"])
                                diagnostics["接口请求数"] += 1
                            except Exception as exc:
                                diagnostics["接口错误"].append({
                                    "入口": domain + "相关推荐标签核验", "视频BVID": video["bvid"],
                                    "错误": type(exc).__name__, "详情": str(exc)[:240],
                                })
                                continue
                            if not _contains_any(" ".join(tags), markers):
                                continue
                            video["matched_tags"] = tags
                        if _merge(merged, video):
                            diagnostics["入口新增合规数"][domain] = diagnostics["入口新增合规数"].get(domain, 0) + 1
                            next_frontier.append(video["bvid"])
            related_frontier = next_frontier

    # Related recommendations enlarge both focused domains without using keyword search.
    ai_anime_seeds = [
        v["bvid"] for v in merged.values() if "AI生成与二次元" in (v.get("pool_sources") or [])
    ][:20]
    genshin_seeds = list(GENSHIN_SEEDS) + [
        v["bvid"] for v in merged.values() if "原神" in (v.get("pool_sources") or [])
    ][:20]
    expand_related("AI生成与二次元", ai_anime_seeds, ANIME_MARKERS)
    expand_related("原神", genshin_seeds, GENSHIN_MARKERS)
    videos = list(merged.values())
    counts = {
        name: sum(name in (v.get("pool_sources") or []) for v in videos)
        for name in ("热门视频", "AI生成与二次元", "原神")
    }
    diagnostics["各域合规数"] = counts
    diagnostics["合规唯一候选数"] = len(videos)
    diagnostics["时长范围秒"] = f"{min_duration}-{max_duration}"
    diagnostics["是否达到目标"] = len(videos) >= target
    if len(videos) < target:
        diagnostics["供给不足"] = f"严格条件下仅发现{len(videos)}条合规候选；未放宽72小时、{min_duration}-{max_duration}秒、播放量>{min_views}。"
    return videos, diagnostics


def collect_video_asset(session: requests.Session, video: dict[str, Any], media_dir: Path) -> dict[str, Any]:
    """Download the full public MP4 video (with audio) and subtitles for native video recognition."""
    view = _json(session.get(API + "/x/web-interface/view", params={"bvid": video["bvid"]}, timeout=(8, 20))).get("data") or {}
    video["page_description"] = str(view.get("desc") or "")
    cid = int(view.get("cid") or ((view.get("pages") or [{}])[0].get("cid") or 0))
    video["cid"] = cid
    video["subtitles"] = []
    if not cid:
        raise RuntimeError("B站未返回有效视频分P CID")
    try:
        player = _json(session.get(API + "/x/player/v2", params={"bvid": video["bvid"], "cid": cid}, timeout=(8, 20))).get("data") or {}
        for sub in ((player.get("subtitle") or {}).get("subtitles") or [])[:2]:
            url = str(sub.get("subtitle_url") or "")
            if url.startswith("//"):
                url = "https:" + url
            if url:
                body = session.get(url, timeout=(8, 20)).json().get("body") or []
                video["subtitles"] += [{"from": x.get("from"), "to": x.get("to"), "content": x.get("content", "")} for x in body]
        video["subtitles"] = video["subtitles"][:300]
    except Exception:
        pass
    play = _json(session.get(API + "/x/player/playurl", params={"bvid": video["bvid"], "cid": cid, "qn": 32, "fnval": 0}, timeout=(8, 20))).get("data") or {}
    media_url = ((play.get("durl") or [{}])[0]).get("url")
    if not media_url:
        raise RuntimeError("B站未返回公开视频地址")
    media_dir.mkdir(parents=True, exist_ok=True)
    media = media_dir / f"{video['bvid']}.mp4"
    with session.get(media_url, stream=True, timeout=(10, 90), headers={"Referer": video["url"]}) as resp:
        resp.raise_for_status()
        with media.open("wb") as fh:
            for chunk in resp.iter_content(1024 * 1024):
                if chunk:
                    fh.write(chunk)
    size = media.stat().st_size if media.exists() else 0
    if size <= 0:
        raise RuntimeError("下载的公开视频文件为空")
    video["video_path"] = str(media.resolve())
    video["video_size_bytes"] = size
    video["analysis_mode"] = "native_video_recognition"
    return video
