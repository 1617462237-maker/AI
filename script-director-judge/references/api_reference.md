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

## 导演裁决输出契约

```json
{
  "best": 2,
  "reason": "候选2准确描述了围裙女子倾白的动作，与帧画面一致；候选1漏掉了窗口火光。",
  "optimization_point": "",
  "final_script": "..."
}
```

- `best`：候选序号，1 基整数。
- `reason`：必须引用抽帧画面中可见的事实作为依据。
- `optimization_point`：强制格式「原片可见事实（帧号 + 看到什么）→ 原稿错在哪 → 改成什么」；无事实错误填空字符串。禁止创作性建议（如"加强情绪""优化运镜"）。
- `final_script`：定稿脚本全文。
