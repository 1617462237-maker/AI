# 脚本导演裁决 Skill — API 与规则参考

## 视觉模型调用协议

统一走 OpenAI 兼容 `/v1/chat/completions`，配置读自 `C:/Users/HP/.workbuddy/models.json`：

```json
{
  "model": "<id>",
  "messages": [{"role":"user","content":[
    {"type":"text","text":"..."},
    {"type":"image_url","image_url":{"url":"data:image/jpeg;base64,..."}}
  ]}],
  "max_tokens": 2500,
  "temperature": 0.7
}
```

请求头：`Authorization: Bearer <apiKey>`、`Content-Type: application/json`。

## 通道状态（实测 2026-12-07）

| 模型 | 图片支持 | 状态 |
|---|---|---|
| qwen4-max | 是 | 可用，候选1 默认（约 3.4s） |
| doubao-seed-2-0-pro | 是 | 可用，候选2 默认 + 导演终审首选（约 10.9s） |
| qwen3.8-max | 是 | 可用，候选3 默认（约 11.6s） |
| doubao-seed-2-0-lite | 是 | 可用，降级池首位 |
| doubao-seed-2-1-pro | 是 | 可用但慢（约 53.9s），降级池 |
| deepseek-flash | 是 | 输出落在 reasoning_content，易截断，备用 |
| glm-5.2 | 否 | 仅文本，不可用 |
| qwen3.7-max | 标记是 | content 结构不符，不可用 |
| gpt-* | 是 | HTTP 403 额度不足 |
| NovaMind-1111 | - | HTTP 503 model_not_found |

三版候选必须来自三家不同厂商模型；降级按顺序换且已占用模型不复用。

## 裁决阈值

- 候选脚本相似度：字符级 Jaccard ≥ 0.82 判为"相同"，**仅作导演风险提示**，不作为跳过依据。
- 归一化时去除空白与中英文标点，只比对有效字符集合，避免格式差异干扰。
- `director_used` 恒为 `true`：三版全同 / 两同一异 / 全不同都必须由导演对照抽帧画面终审。

## 连续帧序列（V1.1 动作证据带）

- `build_seq_indexes(work, key_indexes)`：以关键帧为锚，每秒取 2 帧，上限 `SEQ_MAX_FRAMES=16`，少于 `SEQ_MIN_FRAMES=4` 帧退回关键帧模式。
- `SEQ_RANGE_FPS=5`：帧号换算原片秒数 `sec=(帧号-1)/5`；送入导演时每帧标注 `[帧 N｜X.X秒]`。
- 导演须先写 `motion_track`（起始→中间→结束姿态 + 明确方向），重点核验抬起/落下、靠近/分开、进入/离开三类动作反转。
- 命令可用 `--seq 帧号列表` 手工指定连续帧序列。

## 导演裁决输出契约（V1.1）

```json
{
  "motion_track": "帧5 女子双手由胸前分开(0.8s)→贴合相拥(1.6s)，方向为靠近而非分开",
  "best": 2,
  "reason": "候选2的动作方向与连续帧序列一致；候选1把相拥写成分开，与帧5~9相反。",
  "optimization_items": [
    {"frame": "帧3", "fact": "女子右手竖握发光短剑，剑尖朝下贴脸", "draft_error": "候选2写成『斜持长矛』", "fix": "发光短剑竖握贴脸、剑尖朝下"}
  ],
  "optimization_point": "帧3：发光短剑竖握贴脸、剑尖朝下（原稿误写为斜持长矛）",
  "final_script": "..."
}
```

- `motion_track`：基于带秒数的连续帧序列写动作方向与起止姿态；连续帧不可用时，方向不确定处必须写"不确定"。
- `best`：候选序号，1 基整数。
- `reason`：必须引用抽帧画面中可见的事实作为依据。
- `optimization_items`：数组，每条事实错误一个对象，`frame`/`fact`/`draft_error`/`fix` 四字段缺一不可。
- `optimization_point`：与 `optimization_items` 同批优化点的展示文本，用分号「；」连接，条数须与数组一致；无事实错误时数组为 `[]`、文本为空字符串。
- `final_script`：定稿脚本全文，**每一条 `fix` 必须真实落进正文**，否则校验不通过。

## 自检与退回（V1.1）

- `validate_items(items, final_script, min_overlap=0.34)`：对每条 `fix` 计算二元组覆盖率；空壳条目（四字段缺一）或覆盖率 < 0.34 判为不合格。
- 不合格时把问题清单回灌给导演重做，最多 3 轮；`checks` 数组留痕每轮 `round`/`items`/`ok`/`problems`。
- 3 轮仍不合格：中止该镜裁决（`sys.exit(1)`），不静默放行、不采信旧稿。
- `judge_result.json` 新增字段：`motion_track` / `seq_frames` / `optimization_items` / `checks`。
