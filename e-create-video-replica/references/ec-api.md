# 易创 REST API 协议速查（2026-12-01 实测）

基址 `https://ec.adsl.cn/prod-api`，认证头 `Authorization: Bearer <Admin-Token JWT>`。

## 素材上传（三连，multipart 在第二步）

```
POST /material/upload/init      {name, size}                 → data.materialId
POST /material/upload/part      multipart: materialId, partNumber(1起), file → data.etag
POST /material/upload/complete  {materialId}                 → data.url
```

注意：PUT /upload/{mid} 已废弃（405）；partNumber=0 报 422。

## 视频复刻

```
POST /tool/video-replica
  {taskName, mode:"replica", videoId, textModel, transcriptModel, visionModel, resolution, ratio}
  → data.taskId
```

模型：text=deepseek-flash, transcript=qwen-audio-3.0-asr-flash, vision=deepseek-flash

```
GET  /task/{task_id}                                        → 任务详情（含 videoReplica 子结构）
PUT  /tool/video-replica/{task_id}/references               → 保存参考图+角色映射
PUT  /tool/video-replica/{task_id}/script                   → 改剧本
POST /tool/video-replica/{task_id}/storyboard               → 提交分镜（必填 task_id+script）
PUT  /tool/video-replica/{task_id}/shots                    → 改分镜（脚本/时长/模型）
POST /tool/video-replica/{task_id}/generate                 → 生成（shots[] + planVersion）
PUT  /tool/video-replica/{task_id}/outputs_adopt            → 采用各分镜产出
POST /tool/video-replica/{task_id}/outputs_save             → 保存成片到素材库
DELETE /tool/video-replica/{task_id}/shots/{shot_index}     → 删分镜
GET  /tool/video-replica/featureModels?groupName=...        → 查套餐模型
```

## 任务状态机

| status | currentStep | 含义 | 下一步 |
|---|---|---|---|
| running | analyze | 解析中 | 等 awaiting_storyboard |
| awaiting_storyboard | analyze | 解析完成，待提交分镜 | PUT references → POST storyboard |
| running | storyboard | 分镜生成中 | 等分镜完成 |
| running | generate | 视频生成中 | 等产出 |
| success / failed / cancelled | - | 终态 | - |

## videoReplica 子结构

- `script`: 完整剧本，角色用 `{角色名}` 占位，提交分镜前替换为 `@图片N`
- `characters[]`: {name:"{白裙小女孩}", appearance, characterId}
- `referenceImages[]`: 参考图（保存 references 后回填）
- `characterRefMapping`: 角色名(无大括号)→图序号(1基)
- `transcriptSegments[]`: 原片对白 {start, end, text}
- `shotsTimeline.shots[]`: 解析出的分镜时间轴 {shot, start, end, duration, description, dialogues, events}
- `shots[]`: 提交后的分镜
- `planVersions`: 方案版本

## 已知坑

- 18703 端口不通，全部走 443
- JWT 会因「未勾记住我(30分钟)」或「同机重新登录」失效；失效后请用户从 Cookie Admin-Token 重新复制
- 上传图片前核实真实扩展名（PNG 误命名 .jpg 会失败）
- 创建任务缺 3 个分析模型会 422
