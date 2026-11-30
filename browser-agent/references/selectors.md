# 元素定位策略

`snapshot` 会自动扫描页面可交互元素，并给每个元素分配一个稳定 `ref`（如 `e3`），
同时记录其唯一 CSS `selector` 与语义 `sig`（标签+文本+关键属性）。

## 推荐优先级

1. **`ref`（最稳）**：`snapshot` 后直接用返回列表里的 `ref`。引擎内部已校验选择器唯一。
2. **裸 `selector`**：当页面动态重渲染导致 `ref` 失效时，用动作参数传 `selector`。
   - CSS：`"selector":"#username"`、`"selector":"input[name='q']"`
   - XPath：`"selector":"xpath=//button[contains(.,'提交')]"`
3. **`eval` 自由匹配**：执行页面 JS，按文本/条件找元素。
   ```json
   {"js":"() => { const b=[...document.querySelectorAll('button')].find(x=>x.innerText.includes('下一页')); return b ? b.click() : 'no-next'; }"}
   ```

## 何时 ref 会失效

- 页面发生整页跳转或大规模重渲染（SPA 路由切换、列表刷新）。
- 解决方案：**重新 `snapshot`** 获取新 `ref`，或用上一次返回的 `selector` 兜底。

## 文本匹配技巧

- 精确点击含特定文字的链接/按钮：
  ```json
  {"js":"() => { const a=[...document.querySelectorAll('a')].find(x=>(x.innerText||'').includes('导出')); a && a.click(); return a?a.innerText:'NOT_FOUND'; }"}
  ```
- 读取表格全部行：
  ```json
  {"js":"() => Array.from(document.querySelectorAll('table tbody tr')).map(r=>r.innerText.replace(/\\s+/g,' ').trim())"}
  ```

## 提取数据

- 取文本：`extract {"ref":"e7"}` 或 `extract {"selector":"#price","attr":null}`
- 取属性：`extract {"selector":"a.detail","attr":"href"}`
- 复杂结构：用 `eval` 返回任意 JSON 序列化结果（数字/字符串/数组/对象均可）。

## 等待与稳定性

- 引擎默认 15s 超时并自动等待元素"可操作"（可见+启用）。
- 导航后若页面懒加载，可先 `scroll` 触发，再 `snapshot`。
- 元素在 iframe 内时，需在 `eval` 内用 `iframe.contentDocument` 访问（引擎未自动穿透 iframe）。
