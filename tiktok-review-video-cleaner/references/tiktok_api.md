# TikTok Marketing API 参考（v1.3）

本文件供 `scripts/tiktok_cleaner.py` 排障与手动核查使用。脚本只用 Python 标准库直接调 HTTP 接口，不依赖官方 SDK。

## 1. 获取 Access Token（一次性准备）

1. 访问 [TikTok for Business Developers](https://business-api.tiktok.com/portal/) 创建/进入开发者应用。
2. 应用里确认已开通 **Marketing API**，拿到 `App ID` 与 `Secret`。
3. 在应用后台完成广告主授权（OAuth），scope 至少需要：
   - 读广告：`AD_READ`
   - 读/删素材：文件素材权限（`FILE` 相关 scope，如 `FILE_DELETE`，具体以开发者门户当前清单为准）
4. 用授权码换取 access token（长时 token 需申请，一般默认 1 小时有效期；后台可申请长期 token）。示例 curl：

```bash
curl -X POST 'https://business-api.tiktok.com/open_api/v1.3/oauth2/access_token/' \
  -H 'Content-Type: application/json' \
  -d '{"app_id":"<APP_ID>","secret":"<SECRET>","auth_code":"<AUTH_CODE>"}'
```

5. 把返回的 `access_token` 与广告主 ID 写入 `~/.workbuddy/tiktok-cleaner/config.json`（模板见 `assets/config.example.json`）。
   - 广告主 ID 即后台 URL 的 `aadvid=` 参数（用户当前账号：`7711274679440490497`）。
   - Token 只放在本机配置目录，不要提交到任何仓库/共享位置。
6. 校验：`python scripts/tiktok_cleaner.py doctor --advertiser-id 7711274679440490497`。

凭证读取优先级：`--token` 参数 > 环境变量 `TIKTOK_ACCESS_TOKEN` > config.json 的 `access_token`。

## 2. 用到的端点（base: https://business-api.tiktok.com/open_api/v1.3）

| 端点 | 方法 | 用途 | 关键参数 |
|------|------|------|----------|
| `/ad/get/` | GET | 拉广告列表（分页） | `advertiser_id`, `page`, `page_size`, `fields`, 可选 `filtering` |
| `/creative/get/` | GET | 查广告引用的创意/视频 | `advertiser_id`, `filtering`(如 `{"ad_ids":[...]}`), `fields=["creative_id","ad_id","video_id"]` |
| `/file/video/ad/info/` | GET | 查视频素材信息（名称等） | `advertiser_id`, `video_ids`(JSON 数组) |
| `/file/video/ad/delete/` | DELETE | 删除视频素材 | body: `{"advertiser_id":"...","video_ids":[...]}` |

说明：

- 所有请求同时带 query 参数 `access_token` 和 header `Access-Token`（兼容两种网关校验方式）。
- `fields`、`filtering` 用 JSON 字符串传参（脚本内 `json.dumps`）。
- 删除端点个别网关不支持 DELETE + body，脚本会对 HTTP 405/400/网络错误用 **POST 同一路径重试一次**兜底。
- `ad/get` 也可传 `filtering`（如 `primary_status: STATUS_NOT_DELETE`），但本技能为了完整判定**不传状态过滤**，全量拉取后本地判定。

## 3. 卡审判定字段（v1.3）

- `operation_status`：广告操作状态。取值含 `ENABLE` / `DISABLE` / `DELETE` / `AUDIT`（审核中）/ `REJECT`（拒审）/ `FROZEN`（封禁）等。
- `secondary_status`：二级状态，审核中的明细（含 `AUDIT`/审核字样）有时出现在这里。
- `primary_status`：一级状态（投放/删除等）。
- `create_time`：创建时间（`YYYY-MM-DD HH:MM:SS` 或 ISO 格式，脚本兼容解析）。

判定逻辑（脚本 `classify_ads`）：

1. `operation_status == REJECT`，或 combined 字符串命中 reject/disapprov/违规/拒审/未通过 → **拒审**
2. `operation_status == AUDIT` 或 `secondary_status` 含审核特征，且 `create_time` 早于 `now - stuck_hours` → **审核超时**
3. `operation_status == FROZEN` 且开启 `--include-frozen` → 算拒审

## 4. 常见错误码速查

成功：`code == 0`。

**限流/服务端（自动重试）**：`40100`、`40101`、`40200`、5xxxx 段，HTTP 429/500/502/503/504。脚本指数退避重试最多 3 次。

**视频被广告引用（跳过，不删）**：`60600`、`60604`、`60605`、`60013`、`60014`；或 message 含 used / in use / being used / associated / referenced / 引用 / 使用中 / 关联 / 被使用。→ 报告 `SKIPPED_IN_USE`。

**素材不存在（跳过）**：`60100`、`60101`、`60102`、`40105`；或 message 含 not exist / not found / 不存在。→ 报告 `SKIPPED_NOT_FOUND`。

其他非零 code：报告 `FAILED`，附 code+message，人工核查。

## 5. 输出与状态

- 报告目录（默认 `~/.workbuddy/tiktok-cleaner/reports/`）：`scan_*.csv/json`、`clean_*.csv/json`、`clean_dryrun_*.csv/json`。CSV 为 utf-8-sig（Excel 直接打开不乱码）。
- 状态文件（默认 `~/.workbuddy/tiktok-cleaner/state/processed.json`）：`deleted` / `skipped` / `failed` 三个 dict，键为 video_id、值为处理时间。重复运行自动跳过 `deleted` 中的视频（幂等）。
- 报告行字段：`video_id, video_name, reason, referencing_ad_ids, referencing_ad_names, status, action, skipped_reason`。
  - `action` 取值：`DELETED` / `SKIPPED_IN_USE` / `SKIPPED_NOT_FOUND` / `FAILED` / `WOULD_DELETE`（dry-run）。

## 6. 排障

| 现象 | 处理 |
|------|------|
| `doctor` 报 token 无效（code 40105 等） | Token 过期或未授权该广告主；重新 OAuth 获取，确认 scope 覆盖 |
| `ad/get` 返回空 | 确认 `advertiser_id` 正确（URL `aadvid=`）；账号下无广告 |
| creative/get 按 ad_ids 过滤报错 | 脚本自动降级为全量分页 + 客户端过滤（日志有 `[warn]` 提示），不影响结果 |
| 删除返回非 2xx 且 POST 兜底也失败 | 查看 message；若是权限不足，需给应用补素材删除 scope 后重试 |
| 中文乱码 | 脚本已强制 stdout UTF-8；Windows 下用 `python`（3.8+）运行即可 |
