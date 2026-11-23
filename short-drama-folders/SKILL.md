---
name: short-drama-folders
description: Create batch episode/short-drama folders from Chinese+English title pairs. Use when the user pastes tab-separated bilingual titles (Chinese\\tEnglish), specifies a target directory, and wants folders named as "EnglishTitle中文Title" with English spaces preserved and no space between the two parts. Also handles renaming existing folders to match this convention. Trigger words: 短剧文件夹、批量建文件夹、剧集文件夹、海外短剧.
agent_created: true
---

# Short Drama Folder Creator

## Overview

Batch-create Windows folders for overseas short drama episodes. Each folder name follows:

```
<English Title><Chinese Title>
```

- English title comes FIRST, Chinese title appended directly after
- Spaces within the English title are preserved
- No space between the English part and the Chinese part

Example: `Taking Down My Ungrateful Daughter白眼狼女儿制裁计划`

## Workflow

### Step 1: Parse the Input

User provides a list of title pairs. Each line contains a Chinese title and an English title separated by a tab (`\t`). The order of elements on each line may vary — detect which side contains Chinese characters and which contains English.

Count the lines — the user typically states the total count (e.g. "共12个"). If the count doesn't match, ask briefly.

The user also specifies a target directory, either by `@`-mentioning a folder path or stating it explicitly.

### Step 2: Construct Folder Names

For each pair:
1. Take the English title — keep all internal spaces as-is
2. Append the Chinese title directly (no space in between)
3. The result is: `<English with spaces><Chinese>`

Remove the `-英文` / `- 英文` / `-English` suffix from any part if present (the user sometimes pastes folder names that include this suffix from a previous batch).

Do NOT remove commas, apostrophes, exclamation marks, colons (Chinese `：`), or other punctuation — these are valid in Windows folder names. Only strip the `-英文` suffix.

### Step 3: Create Folders

Use `mkdir` for all folders in a single command. Run from the target directory with `cd <target> && mkdir "name1" "name2" ...`.

After creation, run `ls` to verify all folders exist.

### Step 4: Renaming Existing Folders

If the user asks to rename existing folders (e.g. to swap Chinese/English order or add/remove spaces):
- Use `mv` to rename each folder
- Handle all renames in a single chained command with `&&`
- Verify with `ls`

## Common Variations

| Request | Handling |
|---------|----------|
| "不要有空格" / "no spaces" | Remove ALL spaces (including within English) |
| "英文在前" / "English first" | English title before Chinese |
| "英文的空格保留" | Keep spaces in English, strip only the join gap |
| "不需要-英文" | Strip `-英文` suffix from each name |
| Screenshot input | Read the image, extract all folder names, then apply rules |

## Complete Workflow: Folders → Copy Episodes

This skill is the first half of a complete short drama pipeline:

1. **short-drama-folders** (this skill) — batch-create the folder structure with correct bilingual naming
2. **short-drama-copy** — match each folder name to the network share (`\\192.168.10.205\e\漫剧管理`), locate the `压缩后` subdirectory, and copy MP4 episodes (default 1–15) into each folder

When the user says "建文件夹并且拷贝素材" or "全套流程", run both skills in sequence:
1. First, create folders using the rules in this skill
2. Then invoke `short-drama-copy` with the same target directory

The folder naming convention (`<EnglishTitle><ChineseTitle>`) is shared between both skills — the copy skill's keyword matching depends on the folder names having both Chinese and English parts.