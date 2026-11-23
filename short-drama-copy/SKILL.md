---
name: short-drama-copy
description: 从漫剧管理网络共享（\\192.168.10.205\e\漫剧管理）中搜索匹配剧名，定位"压缩后"文件夹，将指定集数的 MP4 视频拷贝到本地工作目录。触发场景：用户提到"拷贝素材"、"拷贝剧集"、路径含"苏月圆/0海外/小独家"，或需要从漫剧管理共享拉取压缩后的视频到本地剧名文件夹。
agent_created: true
---

# 短剧素材拷贝

## 概述

将漫剧管理网络共享上已压缩的短剧 MP4 文件按集数范围批量拷贝到本地对应剧名文件夹。
自动完成：提取剧名关键词 → 搜索网络共享 → 匹配"压缩后"目录 → 拷贝指定集数范围的文件。

## 网络共享路径

漫剧管理素材位于网络共享 `\\192.168.10.205\e\漫剧管理`（本机映射为 `\\e\漫剧管理`，需通过 `Get-SmbMapping` / `net use` 确认可达）。

素材按供应商分布在以下子目录：

| 供应商 | 子目录 | 说明 |
|--------|--------|------|
| 顺丰 | `顺丰\<日期>\<剧名>-英文\压缩后\` | 主要来源 |
| 兑吧 | `兑吧\<日期>\<剧名>-英文\压缩后\` | 部分剧集来源 |

## 触发条件

当满足以下任一条件时，加载此 skill：

- 用户提到"拷贝素材"、"拷贝剧集"、"拷贝 1-15 集"
- 用户指定源目录路径包含 `苏月圆/0海外/小独家`
- 用户需要从 `漫剧管理` 或 `\\192.168.10.205\e` 拉取压缩后视频

## 执行流程

### 方案 A：使用自动化脚本（优先）

调用 `scripts/copy_episodes.ps1` 完成全流程：

```powershell
powershell -ExecutionPolicy Bypass -File "<skill_dir>/scripts/copy_episodes.ps1" `
    -SourceDir "C:/苏月圆/0海外/小独家/11.10" `
    -EpisodeStart 1 -EpisodeEnd 15
```

**参数说明：**

| 参数 | 必填 | 默认值 | 说明 |
|------|------|--------|------|
| `SourceDir` | 是 | - | 本地目标根目录（含剧名子文件夹） |
| `NetworkBase` | 否 | `\\192.168.10.205\e\漫剧管理` | 网络共享根路径 |
| `SearchDirs` | 否 | `"顺丰","兑吧"` | 需搜索的供应商子目录 |
| `EpisodeStart` | 否 | `1` | 起始集号 |
| `EpisodeEnd` | 否 | `15` | 结束集号 |
| `WhatIf` | 否 | `$false` | 仅预览匹配结果，不实际拷贝 |

**建议先 `-WhatIf` 预览确认匹配正确后再实际执行。**

脚本会自动：
1. 读取 `SourceDir` 下所有剧名子文件夹
2. 从文件夹名提取中文/英文关键词
3. 递归扫描 `NetworkBase` 下 `SearchDirs` 的目录树
4. 关键词匹配 → 定位"压缩后"子目录
5. 按集号范围（如 001~015）筛选并拷贝 MP4 文件

### 方案 B：手动匹配（脚本匹配失败时使用）

当脚本无法匹配某些剧名时，手动执行以下步骤：

**步骤 1 — 提取关键词**

从源文件夹名提取中文和英文关键词。文件夹名格式有两种：
- 中文在前：`MVP的隐秘宝宝TheMVP'sHiddenBaby`
- 英文在前：`Billionaire Wife's Merciless Payback亿万妻子的无情复仇`

拆出中文关键词（3 字以上连续中文字符）和英文关键词（4 字符以上连续英文单词）。

**步骤 2 — 搜索网络共享**

使用 PowerShell 递归搜索：

```powershell
$base = "\\192.168.10.205\e\漫剧管理"
Get-ChildItem $base -Directory -Recurse -Depth 4 -ErrorAction SilentlyContinue |
    Where-Object { $_.Name -match "压缩后" } |
    Select-Object FullName
```

或按关键词搜索：

```powershell
$keywords = @("关键词1", "关键词2")
Get-ChildItem $base -Directory -Recurse -Depth 4 -ErrorAction SilentlyContinue |
    ForEach-Object {
        foreach($kw in $keywords) {
            if($_.Name.Contains($kw)) { Write-Output $_.FullName; break }
        }
    }
```

**步骤 3 — 构建映射并拷贝**

确认"压缩后"路径可用后，使用 PowerShell `Copy-Item` 拷贝，按 `0*(1[0-5]|[1-9])` 正则筛选 1-15 集。

```powershell
$episodes = Get-ChildItem "<压缩后路径>" -Filter "*.mp4" |
    Where-Object { $_.BaseName -match '^0*(1[0-5]|[1-9])$' } |
    Sort-Object Name
foreach($ep in $episodes) {
    Copy-Item $ep.FullName -Destination "<目标文件夹>\$($ep.Name)" -Force
}
```

**步骤 4 — 验证**

拷贝完成后逐文件夹核验文件数量：

```powershell
Get-ChildItem "C:/苏月圆/0海外/小独家/<日期>" -Directory | ForEach-Object {
    $cnt = (Get-ChildItem $_.FullName -Filter "*.mp4").Count
    "$($_.Name) | $cnt 个文件"
}
```

## 关键约定

- 源文件夹命名格式为 `<英文剧名><中文剧名>`（推荐）或 `<中文剧名><英文剧名>`，中英文之间无分隔符。此格式与 **short-drama-folders** 技能创建的文件夹一致
- 视频文件按三位数字命名（如 `001.mp4`、`015.mp4`），位于各自的"压缩后"子目录
- 默认拷贝 1-15 集，可根据需求调整 `EpisodeStart` / `EpisodeEnd`
- 拷贝完成后记录工作日志到 `.workbuddy/memory/YYYY-MM-DD.md`

## 完整工作流：建文件夹 → 拷素材

本技能是短剧素材管线的后半段，与 **short-drama-folders** 配合使用：

```
short-drama-folders          short-drama-copy
(建文件夹)          →        (拷素材)
```

1. **short-drama-folders** — 从双语标题对批量创建 `EnglishTitle中文Title` 格式的文件夹
2. **short-drama-copy**（本技能） — 读取文件夹名提取关键词 → 匹配网络共享 → 拷贝压缩后 MP4

当用户说"全套流程"或"建文件夹并拷贝素材"时，先执行 folders 建目录，再执行 copy 拷视频。

### 前置条件

执行本技能之前，确保目标路径下已存在按规范命名的剧名子文件夹。如果还没有，先调用 **short-drama-folders** 创建。

### 命名一致性

两个技能共用同一套命名规范，确保关键词匹配准确：
- 文件夹名格式：`<EnglishTitle><ChineseTitle>`（英文在前，内部空格保留，中英文无间隔）
- 示例：`Taking Down My Ungrateful Daughter白眼狼女儿制裁计划`

脚本的 `Get-KeywordsFromName` 函数从文件夹名中提取中英文关键词，与网络共享上的目录名（格式为 `<剧名>-英文`）做子串匹配。保持命名一致性可最大化匹配成功率。