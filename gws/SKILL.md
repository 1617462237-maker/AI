---
name: gws
version: "1.0.0"
display_name: "Google Workspace 集成（gws）"
display_name_en: "Google Workspace integration (gws)"
description: "Google Workspace integration capability in the office and document processing domain. Use when the user wants to 集成 Google Workspace，支持 Gmail、Calendar、Tasks、Drive、Docs、Sheets 等全套管理（推荐直接使用 gws，功能更全面）. Triggers: gws, gog. Not for requests unrelated to Google Workspace integration. Risk level L2. 中文触发：gws、gog。"
description_zh: "集成 Google Workspace，支持 Gmail、Calendar、Tasks、Drive、Docs、Sheets 等全套管理（推荐直接使用 gws，功能更全面）。（类别：二、办公与文档处理类；风险等级：中高（可读写邮件与云端文件））当用户需要Google Workspace 集成相关能力、或提到 gws、gog 时使用；与Google Workspace 集成无关的请求不要触发。"
description_en: "Google Workspace integration capability in the office and document processing domain. Use when the user wants to 集成 Google Workspace，支持 Gmail、Calendar、Tasks、Drive、Docs、Sheets 等全套管理（推荐直接使用 gws，功能更全面）. Triggers: gws, gog. Not for requests unrelated to Google Workspace integration. Risk level L2."
agent_created: true
---

# Google Workspace 集成（gws）

## 用途

集成 Google Workspace，支持 Gmail、Calendar、Tasks、Drive、Docs、Sheets 等全套管理（推荐直接使用 gws，功能更全面）。

> 分类：二、办公与文档处理类（office and document processing）  
> 技能类型：Google Workspace 集成  
> 风险等级：中高（可读写邮件与云端文件）  
> 门禁档位：**L2** — 可对外发声或改动账号状态，发送/发布/管理类动作必须逐条取得明确同意。

## 触发条件

- 用户提到 `gws`、需要Google Workspace 集成能力，或提出对应诉求时触发。
- 典型触发词：gws、集成 Google Workspace，支持 Gmail、Calendar、Tasks、Drive、Docs、Sheets 等全套管理（推荐直接使用 gws，功能更全面）。
- 关联技能：gog。

## 何时不要使用

- 与Google Workspace 集成无关的请求：不要触发，交给更合适的技能或直接回答。
- 前置依赖未就绪（未授权 / 缺 CLI / 缺网络）时：**停下并报告**，不要降级为让用户粘贴明文凭据。
- 超出本技能声明范围的目标（其他系统、其他账号）：不越权操作。

## 功能清单

- Gmail、Calendar、Tasks、Drive、Docs、Sheets 全流程管理
- 比 gog 更完整的能力覆盖
- 支持自动化的收发、创建与整理

## 标准操作流程

1. 确认输入来源与输出目标（文件路径、笔记库、邮箱、云端），不擅自上传或外发内容。
2. 按用户指定的格式/模板生成或编辑，保持样式一致、结构清晰。
3. 涉及外部账号（笔记/邮箱/办公套件）时，仅使用已授权的连接，敏感字段走密钥引用而非明文。
4. 批量处理前先用单条样本验证效果，再放量。
5. 交付后说明产物位置与后续可操作的入口。

## 外部依赖与前置检查

- 依赖：Google 账号 OAuth 授权
- 执行前确认依赖已就绪（账号已授权 / CLI 已安装 / 环境变量已设置）。
- 凭据通过环境变量或密钥管理器注入，不落盘、不进版本控制。
- 详细配置见 `references/setup.md`。

## 安全与确认门禁

- 本技能风险等级：**中高（可读写邮件与云端文件）**，对应门禁 **L2**。
- 任何会对外发声、改动账号状态、动资金或不可逆的写操作，**必须逐条取得用户的明确授权**后再执行。
- 生产环境 / 付费 / 影响他人的动作，先做沙箱或单条样本验证。
- 密钥与令牌走环境变量或密钥引用，绝不写入技能文件、命令行参数或对话明文。
- 若前置依赖未就绪（未授权、缺 CLI、缺网络），**停下并报告**，绝不回退到让用户粘贴明文凭据。
- 详细规则见 `references/security.md`。

## 典型使用场景

1. 办公自动化首选方案
2. 需要更全面的 Google 套件操作

## 使用提示

原文档标注：推荐直接使用 gws 替代 gog。

## 备注

- 关联技能：gog。
- 本技能由规划规格 README 自动落地生成，操作细节（具体 API/CLI/连接）应在接入真实运行时补全。
- 通用铁律：先验证现状 → 列影响面 → 取得确认 → 再执行；不可逆或涉钱/涉密的动作用最高门禁。
