# 常见任务模板

每个模板都是"观察→决策→执行→验证"循环的具体展开。步骤中的 `eN` 为示意 ref，
实际应用时要先 `snapshot` 取得真实 ref。

## 1. 自动登录

```text
launch  {"browser":"chromium","headless":false,"profile":"C:/Users/A/.browser_profiles/default"}
goto    {"url":"https://example.com/login"}
snapshot
fill    {"ref":"e1","text":"<账号>"}     # 用户名框
fill    {"ref":"e2","text":"<密码>"}     # 密码框
click   {"ref":"e3"}                      # 登录按钮
snapshot                                # 验证是否进入登录后页面（检查页面文本/元素）
save_state {"path":"C:/Users/A/.state/login_state.json"}   # 导出登录态，供后续免登录复用
```
无 profile 时首次用 `headless:false` 人工过验证；之后既可复用 `profile`，也可改用 `storage_state` 注入。

## 1.1 登录态免登录复用（两种方式）

**方式 A — storage_state 整体恢复（推荐，保留 localStorage）：**
```text
launch      {"browser":"chromium","headless":true,"storage_state":"C:/Users/A/.state/login_state.json"}
goto        {"url":"https://example.com/dashboard"}   # 已处于登录态
snapshot
```

**方式 B — 仅注入 cookie：**
```text
launch      {"browser":"chromium","headless":true}
goto        {"url":"https://example.com"}             # 先进入目标域
add_cookies {"file":"cookies.json"}                  # 注入从浏览器/抓包导出的 cookie
goto        {"url":"https://example.com/dashboard"}   # 刷新为登录态
snapshot
```

> 若 `goto` 后仍跳回登录页：说明 cookie 与域名不匹配、已过期，或站点依赖 localStorage（改用方式 A 的 `storage_state`）。

## 2. 搜索流程

```text
goto     {"url":"https://www.bing.com"}
snapshot
fill     {"ref":"e1","text":"playwright 教程"}
press    {"key":"Enter"}
snapshot                                 # 等结果加载
scroll   {"to":"bottom"}                  # 触发懒加载
extract  {"selector":"#b_results","attr":null}   # 取结果文本
```

## 3. 表单提交

```text
goto     {"url":"https://example.com/form"}
snapshot
fill     {"ref":"e1","text":"张三"}
fill     {"ref":"e2","text":"zhangsan@x.com"}
select   {"ref":"e3","value":"beijing"}
click    {"ref":"e4"}                     # 提交
snapshot                                 # 验证成功提示 / 跳转
```

## 4. 表格/列表数据抓取

```text
goto     {"url":"https://example.com/list?page=1"}
loop:
  snapshot
  eval  {"js":"() => Array.from(document.querySelectorAll('table tbody tr')).map(r=>r.innerText.replace(/\\s+/g,' ').trim())"}
  # 若分页存在：
  eval  {"js":"() => { const n=[...document.querySelectorAll('a')].find(a=>(a.innerText||'').includes('下一页')); if(n){n.click();return true;} return false; }"}
  # 返回 true 则继续循环；false 则结束
```

## 5. 弹窗 / 对话框

- 浏览器原生 `alert/confirm`：Playwright 默认自动 dismiss；如需接受，可在 `scripts` 扩展 `dialog` 处理。
- 页面内自定义弹窗（div 模拟）：当作普通元素 `snapshot` → `click` 关闭按钮。

## 6. 验证码 / 人工介入

当遇到验证码且无法自动通过：
- 用 `headless:false` 打开，截图 `screenshot`，把图片交给用户人工输入。
- 或用 `eval`/`extract` 读取验证码图片 `src`，下载后由用户识别，再 `fill` 结果。

## 7. 下载文件

点击触发下载的按钮后，文件落入浏览器默认下载目录。可用 `headless:false` 并在
`launch` 时通过 `eval` 注入下载行为，或由 Agent 监听下载目录变化（需扩展 `scripts`）。

## 错误处理通用套路

- `goto` 返回 `ok:false` 但带 `warning`：多为加载超时，页面可能已可用，先 `snapshot` 看现状。
- 动作返回元素找不到：重新 `snapshot` 取新 ref，或用 `selector` 兜底。
- 页面跳转到登录页（会话失效）：回到"自动登录"模板。
