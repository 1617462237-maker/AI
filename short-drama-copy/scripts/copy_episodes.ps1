<#
.SYNOPSIS
    从漫剧管理网络共享拷贝压缩后剧集到本地工作目录。
    自动匹配中文剧名，搜索顺丰/兑吧等子目录，找到"压缩后"文件夹并拷贝指定集数。

.DESCRIPTION
    读取源目录下的剧名文件夹 → 在漫剧管理网络共享中搜索匹配目录 →
    定位"压缩后"子目录 → 拷贝指定范围的 MP4 文件。

    匹配逻辑：
    1. 从源文件夹名中提取中文和英文关键词
    2. 递归搜索所有 SearchDirs，找到名称包含任一关键词的文件夹
    3. 确认该文件夹下存在"压缩后"子目录
    4. 拷贝 001.mp4 ~ NNN.mp4 范围内的文件

.PARAMETER SourceDir
    目标源目录，如 "C:/苏月圆/0海外/小独家/11.10"

.PARAMETER NetworkBase
    漫剧管理网络共享根路径，默认 "\\192.168.10.205\e\漫剧管理"

.PARAMETER SearchDirs
    需搜索的子目录列表，默认 @("顺丰", "兑吧")

.PARAMETER EpisodeStart
    起始集号（含），默认 1

.PARAMETER EpisodeEnd
    结束集号（含），默认 15

.PARAMETER WhatIf
    仅预览匹配结果和将要拷贝的文件，不实际执行

.EXAMPLE
    .\copy_episodes.ps1 -SourceDir "C:/苏月圆/0海外/小独家/11.10"

.EXAMPLE
    .\copy_episodes.ps1 -SourceDir "C:/苏月圆/0海外/小独家/11.11" -EpisodeEnd 30 -WhatIf
#>

param(
    [Parameter(Mandatory = $true)]
    [string]$SourceDir,

    [string]$NetworkBase = "\\192.168.10.205\e\漫剧管理",

    [string[]]$SearchDirs = @("顺丰", "兑吧"),

    [ValidateRange(1, 9999)]
    [int]$EpisodeStart = 1,

    [ValidateRange(1, 9999)]
    [int]$EpisodeEnd = 15,

    [switch]$WhatIf
)

[Console]::OutputEncoding = [Text.Encoding]::UTF8
$ErrorActionPreference = "Stop"

# ──────────────────────────────────────────────
# 1. 参数校验
# ──────────────────────────────────────────────
if (-not (Test-Path $SourceDir -PathType Container)) {
    Write-Error "源目录不存在: $SourceDir"
    exit 1
}
if (-not (Test-Path $NetworkBase -PathType Container)) {
    Write-Error "网络共享不可达: $NetworkBase"
    exit 1
}
if ($EpisodeStart -gt $EpisodeEnd) {
    Write-Error "起始集号($EpisodeStart) 不能大于结束集号($EpisodeEnd)"
    exit 1
}

Write-Host "========================================" -ForegroundColor Cyan
Write-Host "  漫剧素材拷贝工具" -ForegroundColor Cyan
Write-Host "========================================" -ForegroundColor Cyan
Write-Host "源目录   : $SourceDir"
Write-Host "网络共享 : $NetworkBase"
Write-Host "搜索范围 : $($SearchDirs -join ', ')"
Write-Host "集数范围 : $EpisodeStart ~ $EpisodeEnd"
Write-Host "========================================" -ForegroundColor Cyan

# ──────────────────────────────────────────────
# 2. 读取源目录下的剧名文件夹
# ──────────────────────────────────────────────
Write-Host "`n[步骤1] 读取源目录下的剧名文件夹..." -ForegroundColor Yellow
$sourceDramas = Get-ChildItem $SourceDir -Directory
if ($sourceDramas.Count -eq 0) {
    Write-Warning "源目录下没有子文件夹"
    exit 0
}
Write-Host "  发现 $($sourceDramas.Count) 个剧名文件夹"

# ──────────────────────────────────────────────
# 3. 缓存网络共享目录树（一次扫描，避免重复递归）
# ──────────────────────────────────────────────
Write-Host "`n[步骤2] 扫描网络共享目录树..." -ForegroundColor Yellow
$networkDirs = @()
foreach ($searchDir in $SearchDirs) {
    $searchPath = Join-Path $NetworkBase $searchDir
    if (-not (Test-Path $searchPath)) {
        Write-Warning "  搜索路径不存在，跳过: $searchPath"
        continue
    }
    Write-Host "  正在扫描: $searchPath"
    $dirs = Get-ChildItem $searchPath -Directory -Recurse -Depth 4 -ErrorAction SilentlyContinue
    $networkDirs += $dirs
    Write-Host "    找到 $($dirs.Count) 个子目录"
}
Write-Host "  共扫描 $($networkDirs.Count) 个网络目录"

# ──────────────────────────────────────────────
# 4. 匹配函数：从文件夹名提取关键词
# ──────────────────────────────────────────────
function Get-KeywordsFromName {
    param([string]$Name)
    $kw = @()

    # 提取所有连续中文字符
    $chineseMatches = [regex]::Matches($Name, '[\u4e00-\u9fff\u3400-\u4dbf]{3,}')
    foreach ($m in $chineseMatches) { $kw += $m.Value }

    # 提取所有连续英文字符（至少4个字符）
    $englishMatches = [regex]::Matches($Name, '[A-Za-z][A-Za-z\s''\-]{3,}[A-Za-z]')
    foreach ($m in $englishMatches) {
        $trimmed = $m.Value.Trim()
        if ($trimmed.Length -ge 4 -and $trimmed -notmatch '^(The|For|Her|His|Its|Our|The|And|Was|Are)\s*$') {
            $kw += $trimmed
        }
    }

    # 去重，按长度降序排列（长关键词更精确）
    return $kw | Sort-Object -Unique | Sort-Object { $_.Length } -Descending
}

# ──────────────────────────────────────────────
# 5. 逐个匹配
# ──────────────────────────────────────────────
Write-Host "`n[步骤3] 匹配剧名并定位'压缩后'文件夹..." -ForegroundColor Yellow
$matchResults = [System.Collections.ArrayList]::new()
$unmatched = [System.Collections.ArrayList]::new()

foreach ($drama in $sourceDramas) {
    $srcName = $drama.Name
    $keywords = Get-KeywordsFromName $srcName
    Write-Host "`n  📁 $srcName"
    Write-Host "    关键词: $($keywords -join ' | ')"

    $foundPath = $null
    $matchName = $null

    foreach ($kw in $keywords) {
        # 在已缓存的网络目录中查找名称包含该关键词的文件夹
        $matches = $networkDirs | Where-Object { $_.Name.Contains($kw) }
        if ($matches) {
            # 取第一个匹配结果（通常是最精确的）
            $match = $matches | Select-Object -First 1
            $foundPath = $match.FullName
            $matchName = $match.Name
            break
        }
    }

    if ($foundPath) {
        $yasuoPath = Join-Path $foundPath "压缩后"
        if (Test-Path $yasuoPath) {
            Write-Host "    ✅ 匹配: $matchName" -ForegroundColor Green
            Write-Host "       压缩后: $yasuoPath"
            [void]$matchResults.Add(@{
                SourceName = $srcName
                DestDir    = $drama.FullName
                SrcDir     = $yasuoPath
                MatchName  = $matchName
            })
        } else {
            Write-Host "    ⚠️  匹配到 '$matchName' 但没有'压缩后'子目录" -ForegroundColor DarkYellow
            [void]$unmatched.Add($srcName)
        }
    } else {
        Write-Host "    ❌ 未找到匹配" -ForegroundColor Red
        [void]$unmatched.Add($srcName)
    }
}

if ($matchResults.Count -eq 0) {
    Write-Error "没有找到任何匹配的剧集素材！"
    exit 1
}

# ──────────────────────────────────────────────
# 6. 构建集号正则（如 001-015 → 0*(1[0-5]|[1-9])）
# ──────────────────────────────────────────────
function Build-EpisodeRegex {
    param([int]$Start, [int]$End)

    if ($Start -eq $End) {
        $padded = "{0:D3}" -f $Start
        return "^$padded$"
    }

    $parts = @()
    # 按位数分组
    $startLen = [string]$Start.Length
    $endLen = [string]$End.Length

    # 简单方案：生成所有集号，构造正则
    if ($End -le 999) {
        # 同位数情况（最常见）
        if ($startLen -eq $endLen) {
            # 对于 001-015, pad=3 → ^0*(1[0-5]|[1-9])$ 不够准确，用列表
            # 改为直接生成数字列表
            $nums = $Start..$End | ForEach-Object { "{0:D3}" -f $_ }
            return $nums
        }
    }

    # 兜底：直接列出所有数字
    $nums = $Start..$End | ForEach-Object { "{0:D3}" -f $_ }
    return $nums
}

$episodePattern = Build-EpisodeRegex $EpisodeStart $EpisodeEnd

# ──────────────────────────────────────────────
# 7. 拷贝文件
# ──────────────────────────────────────────────
Write-Host "`n[步骤4] 拷贝文件..." -ForegroundColor Yellow

$totalCopied = 0
$totalSize = 0
$summary = [System.Collections.ArrayList]::new()

foreach ($result in $matchResults) {
    $srcDir = $result.SrcDir
    $dstDir = $result.DestDir

    # 获取源目录下所有 mp4，筛选目标集号
    $allFiles = Get-ChildItem $srcDir -Filter "*.mp4" -ErrorAction SilentlyContinue

    if ($episodePattern -is [array]) {
        $targetFiles = $allFiles | Where-Object { $episodePattern -contains $_.BaseName }
    } else {
        $targetFiles = $allFiles | Where-Object { $_.BaseName -match $episodePattern }
    }

    $targetFiles = $targetFiles | Sort-Object Name

    $totalInSrc = $allFiles.Count
    $foundCount = $targetFiles.Count

    Write-Host "`n  📁 $($result.SourceName)"
    Write-Host "    源文件总数: $totalInSrc | 目标集数: $foundCount"

    if ($foundCount -lt ($EpisodeEnd - $EpisodeStart + 1)) {
        Write-Host "    ⚠️  预期 $(($EpisodeEnd - $EpisodeStart + 1)) 集，只找到 $foundCount 集" -ForegroundColor DarkYellow
    }

    if ($WhatIf) {
        Write-Host "    [预览模式] 将拷贝以下文件:" -ForegroundColor DarkCyan
        foreach ($f in $targetFiles) {
            Write-Host "      → $($f.Name) ($([math]::Round($f.Length/1KB,1))KB)"
        }
        [void]$summary.Add("$($result.SourceName) => [预览] $foundCount 个文件")
        continue
    }

    $copied = 0
    $batchSize = 0
    foreach ($f in $targetFiles) {
        try {
            Copy-Item $f.FullName -Destination (Join-Path $dstDir $f.Name) -Force -ErrorAction Stop
            $copied++
            $batchSize += $f.Length
        } catch {
            Write-Warning "    拷贝失败: $($f.Name) - $_"
        }
    }

    $sizeMB = [math]::Round($batchSize / 1MB, 0)
    $totalCopied += $copied
    $totalSize += $batchSize
    Write-Host "    ✅ 已拷贝 $copied 个文件 (${sizeMB}MB)" -ForegroundColor Green
    [void]$summary.Add("$($result.SourceName) => $copied 个文件 (${sizeMB}MB)")
}

# ──────────────────────────────────────────────
# 8. 输出汇总
# ──────────────────────────────────────────────
Write-Host "`n========================================" -ForegroundColor Cyan
Write-Host "  执行结果汇总" -ForegroundColor Cyan
Write-Host "========================================" -ForegroundColor Cyan
foreach ($s in $summary) {
    Write-Host "  $s"
}
if (-not $WhatIf) {
    $totalMB = [math]::Round($totalSize / 1MB, 0)
    Write-Host "────────────────────────────────────────" -ForegroundColor Cyan
    Write-Host "  总计: $totalCopied 个文件 | ${totalMB}MB" -ForegroundColor Cyan
}
if ($unmatched.Count -gt 0) {
    Write-Host "`n  ⚠️  未匹配的剧名:" -ForegroundColor Red
    foreach ($u in $unmatched) { Write-Host "    ❌ $u" -ForegroundColor Red }
}
Write-Host "========================================" -ForegroundColor Cyan
