# browser_agent.py 补丁：upload_files 方法

`scripts/ejcop.py upload` 依赖 browser-agent 的 `upload_files` 指令。标准版本没有这个方法，需要手动补两处。

文件：`C:\Users\HP\.workbuddy\skills\browser-agent\scripts\browser_agent.py`

## 1. 在 BrowserSession 类中新增方法

放在 `async def fill(self, params):` 之后：

```python
    async def upload_files(self, params):
        """点击触发文件选择器，并注入本地文件（支持多选）。"""
        loc, sel = await self._resolve(params)
        files = params.get("files") or []
        if isinstance(files, str):
            files = [files]
        async with self.page.expect_file_chooser(timeout=8000) as fc_info:
            await loc.click(timeout=8000)
        chooser = await fc_info.value
        await chooser.set_files(files)
        return {"ok": True, "action": "upload_files", "selector": sel, "count": len(files)}
```

## 2. 在指令路由表注册

找到 `"click": click, "fill": fill, "type": type_text, "select": select,` 这一行，改成：

```python
        "click": click, "fill": fill, "upload_files": upload_files,
        "type": type_text, "select": select,
```

## 3. 验证

```bash
python "C:/Users/HP/.workbuddy/skills/browser-agent/scripts/browser_agent.py" call upload_files '{}'
```

返回内容里若出现 `"ok": false` 且错误是 selector 相关，说明方法已注册（只是缺参数）；若报 `unknown method` 则补丁未生效。

## 注意

- 改完必须重启 serve 进程，旧进程不会加载新代码。
- 该方法是纯增量，不影响 browser-agent 其他指令。
