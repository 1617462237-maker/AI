# 易创平台 API 与模型通道（实测结论）

所有请求前缀：`https://ec.adsl.cn/prod-api`
认证：`Authorization: Bearer <Admin-Token>`（从网页登录后复制，存 `jwt.txt`）

## 1. 复刻任务端点

| 用途 | 方法 | 路径 |
|---|---|---|
| 建复刻任务 | POST | `/tool/video-replica` |
| 查任务快照 | GET | `/tool/video-replica/{task_id}` |
| 读/写分镜表 | GET / PUT | `/tool/video-replica/{task_id}/shots` |
| 触发生成 | POST | `/tool/video-replica/{task_id}/generate` |
| 采用输出 | POST | `/tool/video-replica/{task_id}/outputs/adopt` |
| 保存到素材库 | POST | `/tool/video-replica/{task_id}/outputs/save` |
| 素材详情（取直链） | GET | `/material/{materialId}` |

### 建任务 body

```json
{
  "materialId": "<源视频素材ID>",
  "referenceImageMaterialId": "<参考图素材ID>",
  "taskName": "任务名",
  "aspectRatio": "720x1280",
  "textModel": "qwen4-max",
  "transcriptModel": "qwen4-max",
  "visionModel": "qwen4-max",
  "generateModel": "doubao-seedance-2-0-mini"
}
```

缺 `textModel/transcriptModel/visionModel` 任一 → `422`。

### 生成 body

```json
{ "generateModel": "doubao-seedance-2-0-mini", "generateShotIndexes": [6] }
```

`generateShotIndexes` 省略 = 全部镜头；单镜重试就传单元素数组。

### 生成默认就是音画同出（v2.2 实测）

`generate` 不需要任何音频开关：返回的每段 mp4 都自带 `aac` 音轨（实测 4 秒片段 = 4.064 秒音轨，32 kHz 双声道）。

当分镜只写"嘴唇微动念出台词"、没给台词原文时，**模型会自己编一句对白**——work_18 镜 7 生成的是中文"目标锁定，准备执行。"，口型也按这句中文做。后期再叠英语 TTS，口型必然对不上。

所以：**台词原文 + 语言必须写进 `shots[].script`**（`build`/`submit` 会自动追加"【本镜对白｜原生发声】"），让模型原生用目标语言发声。`voice` 抽检原生音轨，`dub --mode native` 直接保留它。

### 保存响应取 mapping

`POST /outputs/save` 的响应里，`data.updated` 是 `outputId → materialId` 列表：

```json
{ "data": { "updated": [ { "outputId": "2128...", "materialId": "2128..." } ] } }
```

**不要手工猜 outputId**——重试过的镜头 outputId 会变，导致映射错位。`save` 是幂等的，直接重跑一次拿全量映射。

## 2. 任务状态机

```
created → parsing → awaiting_storyboard → awaiting_generate → generating → completed
                 ↘ failed / cancelled
```

- 分镜落库后的状态是 **`awaiting_generate`**（不是 `awaiting_generation`）。
- 轮询目标建议：`awaiting_storyboard,failed,cancelled`。
- **快照覆盖坑**：`GET /{task_id}` 存下的快照会覆盖 `create` 时的响应，所以 taskId 一律从快照 `data.taskId` 取。

## 3. 平台硬约束

| 约束 | 值 | 后果 |
|---|---|---|
| 单镜时长 | 4–15 秒 | <4 或 >15 不落库，`planVersion=0` |
| 自动切分 | 提交分镜后平台按自己节奏重切 | 总时长被拉长（7 镜 30 秒被切成 36 秒） |
| 纠正方式 | `PUT /{task_id}/shots` 重写整张分镜表 | 用 `rc.py force` |
| 下载直链 | `resultUrl` 直接 GET → 403 | 必须 `save` 后走 `/material/{id}` 拿 repository 直链 |

## 4. 模型通道实测

### 视觉 / 文本（OpenAI 兼容 `/v1/chat/completions`）

| 模型 | 结论 |
|---|---|
| `qwen4-max` | ✅ 主用，图片理解稳定（约 3.4s） |
| `doubao-seed-2-0-pro` | ✅ 可用，判断偏保守（约 10.9s） |
| `qwen3.8-max` | ✅ 可用，描述最细（约 11.6s） |
| `doubao-seed-2-1-pro` | ✅ 可用但慢（约 53.9s），仅作降级 |
| `deepseek-flash` | ⚠️ 图能读，但答案写在 reasoning_content，易被截断，仅兜底 |
| `glm-5.2` | ❌ 仅文本，不读图 |
| `gpt-*` | ❌ 403（额度） |
| `qwen3.7-max` | ❌ 400（content 结构不符） |

三版候选取三家不同厂商：`qwen4-max` / `doubao-seed-2-0-pro` / `qwen3.8-max`，同一模型不得占两个槽位；失败按 `FALLBACK_POOL` 换，已占用的模型不复用。三版视角统一为还原原片（人物动作 / 场景道具 / 机位构图），差异只来自观察维度。

导演终审通道：`doubao-seed-2-0-pro` → `qwen4-max` → `qwen3.8-max`，`temperature=0.3`、`max_tokens=4000`；输出解析失败或自检不合格会带问题清单重试，最多 3 轮，均在该通道内切换。V1.1 新增连续帧序列输入（`SEQ_MAX_FRAMES=16` / `SEQ_MIN_FRAMES=4` / `SEQ_RANGE_FPS=5`）与逐条优化点校验（覆盖率阈值 0.34）。

### 图片输入限制

- 单帧 ≤ 2MiB，单次 ≤ 50 张。
- 超限报 `image dimensions exceed max allowed size`。
- 一律喂 `frames/small/`（360×640，q:v 4），原图只在需要细节时单独看。

### 生成模型

默认 `doubao-seedance-2-0-mini`（Seedance 2.0 mini）。

## 5. 复刻剧本格式

平台按"场"解析，每场对应一个分镜。写法：

```
第1场｜标题｜室内固定机位
0.0-2.0秒：画面描述……
2.0-4.0秒：画面描述……
```

- 时间码写在正文里，单位秒，覆盖整镜时长。
- 人物统一写 `@图片1`，对应 `referenceImageMaterialId`。
- 不要留 `{}` 占位符，不要出现 `@图片1@图片1`。
- 每镜只描述**看得见的画面**：机位、景别、主体动作、道具、光线、色调、衔接方式（硬切/连续）。

## 6. 上传素材

分片上传流程见 `e-create-video-replica` Skill。本项目可复用的做法：源片和参考图先上传拿到 materialId，再建复刻任务。

## 7. 常见错误

| 错误 | 原因 | 处理 |
|---|---|---|
| `401` | 网页重新登录顶掉了会话 | 重新复制 Admin-Token 到 `jwt.txt` |
| `422` 缺模型 | create 没带三个 model 字段 | 补齐 |
| `planVersion=0` | 有镜头时长越界 | 回 S3 调整 |
| 某个 traceId 生成失败 | 模型服务瞬时异常 | `retry <镜号>` |
| 下载 `403` | 用了 resultUrl | `save` → `material` |
