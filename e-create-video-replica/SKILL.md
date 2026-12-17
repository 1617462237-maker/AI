---
name: e-create-video-replica
description: 易创(ec.adsl.cn)视频复刻技能。把原视频中的角色替换为参考图人物：上传素材→创建复刻任务→解析→保存参考图映射→分镜→生成→保存成片。适用"复刻/换人/角色替换/视频复刻"需求。认证用易创 Admin-Token(JWT)，模型直调可走自备 nxxt sk- key。
agent_created: true
version: 1.0
---

# 易创视频复刻技能 (v1.0)

把原视频中的角色（如白衣小女孩、黑衣男人、蓝衣女人）替换为参考图中的人物，输出新成片。

## 核心知识

### 端点与认证

| 项目 | 值 |
|---|---|
| 平台地址 | `https://ec.adsl.cn/` |
| MCP 端点 | `https://ec.adsl.cn/prod-api/mcp`（**443 端口，勿用 18703**） |
| REST 基址 | `https://ec.adsl.cn/prod-api` |
| 平台认证 | `Authorization: Bearer <Admin-Token>`（JWT，`eyJ...` 开头） |
| Admin-Token 获取 | 登录 ec.adsl.cn → F12 → Application → Cookies → 复制 `Admin-Token` 值 |
| 自备模型通道 | `https://nxxt.adsl.cn/v1`（OpenAI 兼容），`Authorization: Bearer sk-...`，**密钥不落盘** |

**token 失效常见原因**（平台文档明确）：
- 登录没勾「记住我」→ 30 分钟空闲过期
- 同机新登录顶掉旧会话（app_same_time_login）→ 复用时提醒用户**别在网页重新登录**，或登录后重新复制当前会话 token

**JWT 安全**：token 代表用户全部权限，不得硬编码进脚本提交到公共仓库；本地使用时存在工作区 `jwt.txt` 并加入 .gitignore。

### 复刻流程（6 步状态机）

```
创建任务(mode=replica) → 解析(analyze, 自动生成剧本/角色/分镜时间轴)
→ awaiting_storyboard: 保存参考图映射(references) → 提交分镜(storyboard)
→ 分镜生成(storyboard step) → 生成视频(generate) → 保存成片(outputs_save)
```

任务状态：`running`（含 currentStep: analyze/storyboard/generate）→ `awaiting_storyboard` / `awaiting_generation` / `success` / `failed` / `cancelled`。

### 复刻所需模型分组

创建任务必须带 3 个分析模型，缺一会 422（"请先选择文本分析模型、语音转录模型、视觉分析模型"）：

| 分组 | 别名 | 用途 |
|---|---|---|
| 文本分析 textModel | `deepseek-flash` | 剧本/分镜文本 |
| 语音转录 transcriptModel | `qwen-audio-3.0-asr-flash` | 原片对白转写 |
| 视觉分析 visionModel | `deepseek-flash` | 镜头识别 |

视频生成模型默认取套餐「视频生成」白名单第一个；`get_tool_video_replica_featureModels(groupName)` 可查可选模型。

## 操作步骤

### 1. 上传素材（REST 分片上传协议）

素材上传**不在 MCP 工具列表**，走 REST 三连：

```
POST /prod-api/material/upload/init      JSON {name, size} → {materialId}
POST /prod-api/material/upload/part      multipart {materialId, partNumber(从1起), file} → {etag}
POST /prod-api/material/upload/complete  JSON {materialId} → 完成入库
```

脚本：`scripts/upload_material.py <文件路径>`。上传原视频 + 全部参考图，记录返回的 materialId。

### 2. 创建复刻任务

```
POST /prod-api/tool/video-replica
{taskName, mode:"replica", videoId:<原视频materialId>,
 textModel:"deepseek-flash", transcriptModel:"qwen-audio-3.0-asr-flash", visionModel:"deepseek-flash",
 resolution:"720p", ratio:""}
```

→ 返回 taskId。随后任务进入 running/analyze，自动解析出 `characters`（如 {白裙小女孩}）、`script`、`shotsTimeline`。

### 3. 轮询解析完成

`scripts/poll_task.py <task_id> <次数> <间隔秒> awaiting_storyboard,...`
→ 解析完成状态为 `awaiting_storyboard`，`videoReplica.script` 为完整剧本（角色占位符 `{角色名}`）。

### 4. 保存参考图映射（references）

```
PUT /prod-api/tool/video-replica/{task_id}/references
{referenceImageIds:[图1,图2,图3...], characterRefMapping:{"角色名":1,...}}
```

- `referenceImageIds` **有序**：顺序即 `@图片N` 编号
- `characterRefMapping` 键为角色名**不含大括号**，值为 1 基序号

### 5. 提交分镜（storyboard）

必填 `task_id` + `script`。剧本中角色占位符替换为 `@图片N` 后提交：

```
POST /prod-api/tool/video-replica/{task_id}/storyboard
{task_id, script, resolution:"720p", ratio:"", referenceImageIds:[...], characterRefMapping:{...}, storyboardModel:""}
```

脚本：`scripts/submit_storyboard.py <task_id> <图1id,图2id,...> <角色名=1,角色名=2,...>`
（自动从任务快照读 script、替换占位符、提交）。

### 6. 生成与保存

```
POST /prod-api/tool/video-replica/{task_id}/generate
{task_id, resolution, ratio, planVersion, shots:[{shotIndex, durationSec, title, model, script...}]}

POST /prod-api/tool/video-replica/{task_id}/outputs_save
{task_id, outputIds:[...]}
```

生成完成后逐分镜产出，`put_..._outputs_adopt` 采用各分镜最佳产出，最后 `outputs_save` 保存成片到素材库。

## 脚本清单

| 脚本 | 用途 |
|---|---|
| `scripts/upload_material.py` | 素材分片上传（init→part→complete） |
| `scripts/poll_task.py` | 任务状态轮询（自动保存 task_state.json 快照） |
| `scripts/submit_storyboard.py` | 角色映射+分镜一键提交 |

## 注意事项

- 18703 端口在本机网络不通（超时/502），一律走 443
- 分片上传 partNumber 从 1 开始（0 会 422）
- 图片上传前核对真实扩展名（PNG 误存 .jpg 会被拒）
- 剧本替换占位符后残留 `{` 数为 0 才算替换干净
- 任务快照存 `task_state.json`，含 script/characters/shotsTimeline，是后续步骤的数据源
- **状态字段名**：分镜落库后是 `awaiting_generate`（不是 awaiting_generation），轮询目标 CSV 别写错
- **部分角色替换**：未映射角色的占位符 `{角色名}` 提交前去掉大括号保留角色名，提示模型保持原视频形象；绝不能原样提交残留占位符
- **采用接口**：实际路径 `PUT /tool/video-replica/{id}/outputs/adopt`（斜杠版），下划线版 `outputs_adopt` 会 404
- **剧本合并**：解析剧本多场推荐时长 <4 秒时按内容合并，每场 4–15 秒、总时长尽量贴近原片，否则分镜不落库（planVersion=0）
- **成片音频**：生成分镜自带 AAC 音频（模型复刻原片对白/音效），无对白的安静镜头音量自然偏低，属正常
- **拼接交付**：分镜同规格（720×1280/24fps/aac），用 ffmpeg concat + 重编码（-c:v libx264 -crf 20 -c:a aac）合成一条成片
- jwt.txt 内容若带 `Bearer ` 前缀，脚本已自动去重；脚本参数尾部可传 jwt.txt 路径
