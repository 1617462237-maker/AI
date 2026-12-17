---
name: 剪辑框架
display_name: 剪辑框架
display_name_en: JianYing Editing Framework
description: 剪映全自动化剪辑框架。直接生成并加密剪映专业版草稿文件（draft_info.json），视频/音频/字幕/文字多轨一次铺好，打开剪映即可预览导出，不模拟任何界面点击。已内置剪映 11.7+ 高版本加密兼容、自定义安装路径（含中文路径）探测、PyPI 缺加密模块的坑位修复。仅当用户明确要求生成/新建剪映草稿、把素材文案做成草稿、批量出草稿时加载；只聊剪辑技巧或要教程时不要加载。
version: "2.0.0"
category: video-editing
platform: windows
license: CC-BY-NC-4.0
metadata:
  based_on: jianying-editor 1.0.2 (aoguai/pyJianYingDraft)
  hardened_for: 剪映 11.7+ 加密 ABI 变更
---

# 剪辑框架（jianying-framework）

**核心原理：不点界面，直接写剪映的草稿文件。** 每个草稿是
`%LOCALAPPDATA%\JianyingPro\User Data\Projects\com.lveditor.draft\<草稿名>` 下的一个文件夹，
主文件 `draft_info.json`（剪映 6+ 已加密）。框架用 `pyJianYingDraft`（aoguai 分支）生成内容，
再调本机 `videoeditor.dll` 加密，剪映首页刷新即可看到并打开。

**它是"框架"不是"全自动出片机"：草稿全自动，导出必须人工。** 新版剪映没有可靠的自动导出接口，
`jianying_controller` 只支持剪映 6 以下，勿用。自动上传/发布一律禁止。

---

## 一、本机已固化配置（这台机器直接可用，跳过安装）

| 项 | 值 |
| --- | --- |
| 剪映安装目录 | `C:\苏月圆\软件\JianyingPro`（**自定义路径**，非标准目录） |
| 剪映版本 | 11.9.3.14945（最新版本子目录 `11.9.3.14945`，含 `videoeditor.dll`） |
| Python 解释器 | `C:\Users\HP\.workbuddy\skills\jianying-editor\.venv\Scripts\python.exe` |
| 依赖版本 | `pyJianYingDraft` 0.3.0（**GitHub aoguai 源**，非 PyPI） |
| 草稿目录 | `C:\Users\HP\AppData\Local\JianyingPro\User Data\Projects\com.lveditor.draft` |

**每次运行前设两个环境变量**（框架脚本靠它们定位，不写死路径）：

```bash
export JY_APP_ROOT="C:/苏月圆/软件/JianyingPro"
export WORKBUDDY_PYTHON="C:/Users/HP/.workbuddy/skills/jianying-editor/.venv/Scripts/python.exe"
```

`env_check.py` 自检全绿即可开工。**结论必须是"环境就绪"再往下走。**

---

## 二、铁律（违反必出错，逐条对应真实踩坑）

1. **时间一律写字符串**：`"5s"`、`"1.5s"`。写数字 `5` 会被当微秒截断（`42.5` → 42µs），
   片段错位、莫名 SegmentOverlap。
2. **素材路径必须是本机真实存在的绝对路径**。不存在直接报错，不会生成坏草稿。
3. **多条音频轨必须带 `track` 名**（如"解说"/"BGM"），否则报"存在多个接受 AudioSegment 的轨道"。
4. **音频 dur 不能超过素材实际时长**，长 0.1s 就报"截取范围超出素材时长"。用 mutagen/wave 实测后钳制。
5. **剪映 11.7+ 的加密往返校验会误报**（`decrypt failed: ok_flag=True, output_len=0`）。
   这是 dll 解密 ABI 变了，**密文本身是好的**。框架已自动判定：≥11.7 自动跳过校验，无需手动加参数。
6. **先小后大**：首次出片先用 1 素材 + 1 句字幕的最小草稿验证能打开，再上完整工程。
7. **同名草稿会覆盖**，覆盖前必须先提醒用户。
8. **剪映正在运行时新草稿不刷新**：让用户"进入任意草稿再退出"或重启剪映。
9. **不要手工编辑加密后的 `draft_info.json`**，改内容走重新生成。

---

## 三、工作流程

### 1. 写 spec（JSON）

```json
{
  "name": "草稿名",
  "width": 1080, "height": 1920, "fps": 30,
  "video": [
    {"src": "C:/素材/片段1.mp4", "start": "0s", "dur": "5s", "volume": 1.0},
    {"src": "C:/素材/片段2.mp4", "start": "5s", "dur": "5s", "transition": "叠化"}
  ],
  "audio": [
    {"src": "C:/素材/解说.mp3", "start": "0s", "dur": "10s", "track": "解说"},
    {"src": "C:/素材/bgm.mp3", "start": "0s", "dur": "10s", "volume": 0.3,
     "fade_in": "1s", "fade_out": "1.5s", "track": "BGM"}
  ],
  "text": [{"text": "片尾CTA", "start": "8s", "dur": "2s", "font_size": 8}],
  "srt": {"path": "C:/素材/字幕.srt", "offset": 0}
}
```

| 字段 | 说明 |
| --- | --- |
| `name` | 草稿名，同名覆盖需先提醒 |
| `width`/`height`/`fps` | 画布。竖屏短剧 1080×1920，横屏 1920×1080 |
| `video[]` | `src` 必填；`start`/`dur`；可选 `volume`、`speed`、`transition`、`track` |
| `audio[]` | 同上，另支持 `fade_in`/`fade_out`；多轨必须带 `track` 名 |
| `text[]` | `text`/`start`/`dur`，可选 `font_size`、`color`（0~1 RGB 三元组）、`track` |
| `srt` | `path` 指向 SRT；`offset` 整体时间偏移（秒） |

模板见 `templates/`：`example_spec.json`（横屏通用）、`vertical_drama_15s.json`（竖屏短剧）、
`minimal_verify.json`（最小验证）。

### 2. 生成草稿

```bash
"$WORKBUDDY_PYTHON" <SKILL_DIR>/scripts/create_draft.py --spec spec.json
```

成功输出：`{"ok": true, "draft_name": ..., "draft_path": ..., "encrypted": true}`。
**判定成功的标准**：`encrypted` 为 `true`，且 `draft_info.json` 首字节不是 `{`（是密文 base64 串）。

可选参数：`--draft-dir <路径>` 覆盖草稿目录；`--encrypt` 强制加密；`--no-encrypt` 强制不加密；
`--no-roundtrip` 强制跳过往返校验（一般不用，框架已自动判定）。

### 3. 交付给用户

告诉用户：进入任意草稿再退出（或重启剪映）刷新列表，找到《草稿名》打开，检查画面/字幕/音轨，
微调后手动导出。**导出这步不能替用户做。**

---

## 四、环境自检与排障

```bash
"$WORKBUDDY_PYTHON" <SKILL_DIR>/scripts/env_check.py --human   # 给人看
"$WORKBUDDY_PYTHON" <SKILL_DIR>/scripts/env_check.py           # JSON
```

检查项：Python 解释器 / pyJianYingDraft 版本 / `draft_crypto` 加密模块 / 草稿目录 /
剪映程序（含 `videoeditor.dll` 的版本目录）/ 草稿加密时代 / 高版本校验兼容。

**排障对照表：**

| 现象 | 原因 | 修法 |
| --- | --- | --- |
| 找不到剪映程序 | 自定义安装路径，脚本标准扫描漏了 | 设 `JY_APP_ROOT` 指向剪映根目录 |
| `draft_crypto` 缺失 | 装了 PyPI 官方版（无加密模块） | 从 GitHub aoguai 源装 0.3.0（见下） |
| `decrypt failed: ok_flag=True, output_len=0` | 剪映 ≥11.7 解密 ABI 变化，校验误报 | 框架自动跳过；确认密文首字节非 `{` 即可 |
| 素材不存在 | 路径写错或非本机文件 | 改成真实绝对路径 |
| 草稿列表看不到新草稿 | 剪映在运行，列表未刷新 | 进出任意草稿或重启剪映 |

**装依赖（换机器/重装时）：**

```bash
# PyPI 的 0.3.1 不含 draft_crypto，必须 aoguai GitHub 源
curl -sL -o /tmp/pyjy.zip https://github.com/aoguai/pyJianYingDraft/archive/refs/heads/master.zip
unzip -q /tmp/pyjy.zip -d /tmp/pyjy
"$NEW_PYTHON" -m pip install --force-reinstall --no-deps /tmp/pyjy/pyJianYingDraft-main
"$NEW_PYTHON" -c "from pyJianYingDraft.draft_crypto import encrypt_draft_file; print('crypto ok')"
```

> git clone 走 schannel 可能 `502 / missing close_notify`，直接用 curl 下 zip 更稳。

---

## 五、高级功能

文字花字/气泡、关键帧动画、贴纸、特效、模板复用、转场枚举等，读 `references/api_notes.md`。

## 六、权限与隐私

- **读**：剪映安装目录（版本号与 dll 是否存在）、草稿目录、spec 声明的素材（仅校验存在）。
- **写**：只在剪映草稿目录创建/覆盖**本框架命名**的草稿文件夹，不动用户已有草稿。
- **联网**：仅缺依赖时由用户手动 `pip install`；框架本身不联网。
- **不收集**：不读取、不记录、不外传任何素材内容与用户路径。
