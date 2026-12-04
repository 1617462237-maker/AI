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

## 通道状态（实测 2026-12-04）

| 模型 | 图片支持 | 状态 |
|---|---|---|
| qwen4-max | 是 | 可用（主） |
| qwen3.8-max | 是 | 可用（备） |
| deepseek-v4-pro | 标记是 | 网关剥离图片内容，不可用 |
| gpt-5.5 / 5.6-* / 6-* | 是 | HTTP 403 额度不足 |
| glm-5.3 / glm-5.3-flash | 标记是 | HTTP 503 |
| qwen3.7-max | 标记是 | HTTP 400 |
| NovaMind-1111 | - | HTTP 503 model_not_found |

## 裁决阈值

- 候选脚本相似度：字符级 Jaccard ≥ 0.82 判为"相同"。
- 归一化时去除空白与中英文标点，只比对有效字符集合，避免格式差异干扰。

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
- `optimization_point`：仅"三个都相同"分支填写，且恰好一个、基于画面事实；其余分支为空字符串。
- `final_script`：定稿脚本全文。
