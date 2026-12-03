# nxxt 图生视频 API 要点（自备 key，禁止积分）

## 端点与协议

- Base: `https://nxxt.adsl.cn/v1`（adsl.cn 域名，密钥读取时以此 hostname 识别）
- 提交: `POST /v1/video/generations`
- 查询: `GET /v1/video/generations/{task_id}`
- 均为 Bearer 认证：`Authorization: Bearer <key>`

## 提交 payload（wan3.0-video 等已验证格式）

```json
{
  "model": "wan3.0-video",
  "prompt": "<提示词>",
  "input": {"media": [{"type": "first_frame", "url": "data:image/jpeg;base64,..."}]},
  "duration": 6,
  "resolution": "720p",
  "ratio": "9:16",
  "generate_audio": false
}
```

- 首帧用 data URI 内联 base64，无中间文件。
- 模型可选（项目里验证过）：`wan3.0-video`（真人封面可用、出片快）、`doubao-seedance-2-0-mini`、`doubao-seedance-2-0` 等。换模型前先问询或小样验证，不盲目批量。

## 响应与状态识别（关键坑）

- 提交响应：HTTP 200/201/202 均可；任务号字段可能是 `id` 或 `task_id`，或在 `data`/`output` 嵌套里——**递归查找**（find_task）。
- 轮询状态字段不固定，按优先级取：
  `data.status` → `data.status`（嵌套 data）→ `output.task_status`。
  wan3.0-video 的进度只在 `body.output.task_status`，只看顶层 `status` 会误判。
- 成功状态值：`succeeded` / `success` / `completed`；失败：`failed` / `failure` / `cancelled` / `canceled` / `expired`。
- 视频地址字段：`video_url` / `result_url` / `url`，任意嵌套深度——递归收集（find_urls），拿不到地址**禁止重发**。

## 密钥与脱敏

- 密钥唯一来源：`C:/Users/HP/.workbuddy/models.json`，递归查找 url hostname == `nxxt.adsl.cn` 且有 `apiKey` 的条目；找到 0 个或多个（不唯一）都停止，不猜测。
- 密钥仅进程内使用；所有写盘 JSON（state/request/poll/submission_response）经 clean() 把密钥替换为 `[REDACTED]`。密钥绝不落盘。

## 幂等与续跑（防重复计费）

- `outdir/state.json` 为准：存在即续跑，有 `task_id` 不重发；`status == qc_pass` 直接跳过。
- 封面 SHA256 变化时停止（防止错封面复用旧任务）。
- 轮询默认 15 分钟本地限额（用户规则），超时标记 `timeout_tracked_no_resubmit`，保留任务号；重跑脚本自动续查，绝不重复提交新任务。

## 下载与验证

- 下载内容首字节是 `{` 或 `<` 视为非视频，拒绝写入。
- `xb` 独占写防并发重复下载。
- 落盘后 ffprobe 验证 + 完整解码检查（`ffmpeg -xerror -f null -`）。

## 音频注意

- wan3.0-video 无视 `generate_audio=false`，成片自带 AAC 环境音。
- 效果测试批允许带音轨；正式交付按项目规则静音（ffmpeg `-an` 或 `-map 0:v`）。不要为此反复重生成。

## 模型对"文字保留"提示词的态度

- 实测：无论提示词多严格（文字全程保留/构图固定），wan3.0 类模型通常仍在中后段（如 3.2s 后）裁字或扭曲文字。
- 结论：**提示词路线无效，不要反复调提示词重生成**。文字恢复一律走本技能的镂空贴字（extract_text_layer.py + patch_text_follow.py）。
