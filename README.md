# B 站 AI 创意猎手

从 B 站公开接口筛选并下载短视频，交由支持原生视频理解的 Agent 分析，再分别导出 HyperFrames 和 MiniMax-H3 提示词。采集无需登录。

## 安装

需要 Python 3.10 或更新版本。在 PowerShell 中运行：

```powershell
git clone https://github.com/a3139483642-droid/bili_creative_hunter.git
cd bili_creative_hunter
python -m pip install -r requirements.txt
```

## 1. 采集候选视频

```powershell
python run.py --candidate-pages 10 --skim-limit 300 --analysis-limit 4
```

默认筛选 24 至 96 小时前发布、时长 10 至 45 秒、播放量严格大于 100,000 的视频。若已有 `result.json`，程序会读取其中的用户反馈来调整候选顺序。

采集完成后，批次目录 `workspace/batches/<run_id>/` 中会有 `manifest.json`、`analyses_template.json` 和 `videos/` 下的 MP4。最新批次清单也会写到 `workspace/latest_manifest.json`。

可用以下命令检查 B 站接口直连。程序忽略系统和环境变量代理，仍校验 HTTPS 证书。

```powershell
python run.py --check-network
```

## 2. 分析并导出提示词

让支持原生视频理解的 Agent 读取 `manifest.json` 中的 `video_path`，按同批次的 `analyses_template.json` 填写 `analyses.json`。将命令里的 `<run_id>` 换成实际批次目录名，再校验并导出：

```powershell
python run.py --finalize "workspace/batches/<run_id>/analyses.json" --manifest "workspace/batches/<run_id>/manifest.json"
```

程序校验两套提示词的结构、时长和时间戳，并写入以下文件：

- HyperFrames 单条稿件位于 `prompts/latest/hyperframes/`，汇总位于 `prompts/latest/hyperframes_all.md`。[HyperFrames](https://github.com/heygen-com/hyperframes)
- MiniMax-H3 单条稿件位于 `prompts/latest/minimax_h3/`，汇总位于 `prompts/latest/minimax_h3_all.txt`。[MiniMax-H3](https://github.com/MiniMax-AI/MiniMax-H3)
- `result.json` 保存分析结果，`state.sqlite3` 保存反馈状态。旧的结果文件会备份到 `history/`。

## 本地工作台

导出后运行 `python app.py`，在浏览器中打开本地工作台查看结果、评分和记录反馈。使用上面的 CLI 流程完成采集、Agent 分析和导出。

## 运行单元测试

```powershell
python -m unittest discover -s tests -v
```
