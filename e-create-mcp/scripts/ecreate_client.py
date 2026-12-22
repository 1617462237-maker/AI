"""易创（e-create）Agent 通用客户端：登录换 JWT、业务 HTTP 接口、MCP JSON-RPC、素材库目录与分片上传。

只依赖 Python 标准库（urllib），Windows / Linux 均可直接运行。

安全口径（必须保持）：
- 账号密码只从环境变量（EC_BASE / EC_USERNAME / EC_PASSWORD）或约定 .env 文件读取；
- 禁止打印、记录密码；JWT 只保存在进程内存（self.token），不落盘、不进日志；
- 登录失败不循环重试（连续 5 次密码错误锁 10 分钟）；HTTP 429 按 Retry-After 至多等待重试一次；
- 业务请求默认带 X-Agent-Session，便于操作日志（operator_type=3）溯源。
"""
from __future__ import annotations

import hashlib
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

DEFAULT_BASE = "http://192.168.10.200:18703/prod-api"
MCP_ACCEPT = "application/json, text/event-stream"
LOGIN_RATE_LIMIT_RETRIES = 1


class ECreateError(RuntimeError):
    def __init__(self, stage: str, message: str, details: Any = None) -> None:
        super().__init__(message)
        self.stage = stage
        self.message = message
        self.details = details


def read_env_file(path: str | os.PathLike[str]) -> dict[str, str]:
    values: dict[str, str] = {}
    file_path = Path(path)
    if not file_path.is_file():
        return values
    for raw in file_path.read_text(encoding="utf-8-sig", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def default_env_file() -> Path:
    """默认凭据文件：<技能根>/assets/tools/易创/.env（可被环境变量 EC_ENV_FILE 覆盖）。"""
    return Path(__file__).resolve().parents[1] / "assets" / "tools" / "易创" / ".env"


def load_credentials(
    config: dict[str, Any] | None = None,
    config_file: str | os.PathLike[str] | None = None,
    env_file: str | os.PathLike[str] | None = None,
) -> tuple[str, str, str]:
    """解析 (base_url, username, password)。

    优先级：环境变量 EC_BASE/EC_USERNAME/EC_PASSWORD > config.ecreate.base_url >
    .env 文件中的 EC_*（兼容 AGENT_USERNAME/AGENT_PASSWORD）> DEFAULT_BASE。
    .env 文件路径：显式 env_file > 环境变量 EC_ENV_FILE > config.ecreate.credentials_file
    （相对路径以 config.json 所在目录为基准）> 技能默认 .env。
    """
    ec = (config or {}).get("ecreate") or {}
    file_candidate = env_file or os.environ.get("EC_ENV_FILE") or str(ec.get("credentials_file") or "")
    if file_candidate:
        candidate = Path(str(file_candidate)).expanduser()
        if not candidate.is_absolute():
            base_dir = Path(config_file).expanduser().resolve().parent if config_file else Path.cwd()
            candidate = (base_dir / candidate).resolve()
        env_path = candidate
    else:
        env_path = default_env_file()
    env = read_env_file(env_path) if env_path.is_file() else {}

    base = (
        os.environ.get("EC_BASE")
        or str(ec.get("base_url") or "").strip()
        or env.get("EC_BASE", "").strip()
        or DEFAULT_BASE
    ).rstrip("/")
    username = (
        os.environ.get("EC_USERNAME")
        or env.get("EC_USERNAME")
        or env.get("AGENT_USERNAME")
        or ""
    ).strip()
    password = (
        os.environ.get("EC_PASSWORD")
        or env.get("EC_PASSWORD")
        or env.get("AGENT_PASSWORD")
        or ""
    )
    if not username or not password:
        raise ECreateError(
            "config",
            f"缺少易创登录凭据：请在 {env_path} 配置 EC_USERNAME/EC_PASSWORD（或设置同名环境变量）",
        )
    return base, username, password


def iter_tree_nodes(nodes: Iterable[dict[str, Any]] | None) -> Iterable[dict[str, Any]]:
    for node in nodes or []:
        if not isinstance(node, dict):
            continue
        yield node
        yield from iter_tree_nodes(node.get("children") or [])


def parse_mcp_content(result: dict[str, Any] | None) -> list[Any]:
    """把 MCP tools/call 的 content 块逐块解析。

    列表类工具每项一个内容块，**必须逐块解析**，不能拼成一个字符串再 json.loads。
    文本块能解析为 JSON 时返回解析后的对象，否则返回原字符串。
    """
    blocks: list[Any] = []
    for block in (result or {}).get("content") or []:
        if isinstance(block, dict) and block.get("type") == "text":
            text = str(block.get("text") or "")
            try:
                blocks.append(json.loads(text))
            except ValueError:
                blocks.append(text)
        else:
            blocks.append(block)
    return blocks


def file_md5(path: str | os.PathLike[str]) -> str:
    digest = hashlib.md5()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


class ECreateClient:
    def __init__(
        self,
        base_url: str = DEFAULT_BASE,
        username: str | None = None,
        password: str | None = None,
        *,
        session_id: str | None = None,
        timeout: int = 60,
    ) -> None:
        self.base = str(base_url).rstrip("/")
        self.username = username or ""
        self.password = password or ""
        self.token: str | None = None
        self.session_id = (
            session_id
            or os.environ.get("EC_AGENT_SESSION")
            or f"ecreate-agent-{datetime.now().strftime('%Y%m%d%H%M%S')}"
        )
        self.timeout = timeout

    # ------------------------------------------------------------------ 低层 HTTP
    def _open(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        body: Any = None,
        raw_body: bytes | None = None,
        extra_headers: dict[str, str] | None = None,
        auth: bool = True,
        timeout: int | None = None,
        retry_401: bool = True,
        allow_text: bool = False,
        absolute: bool = False,
    ) -> tuple[int, Any, Any]:
        url = path if absolute else self.base + path
        if params:
            query = urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
            if query:
                url += ("&" if "?" in url else "?") + query
        headers: dict[str, str] = {"Accept": "application/json"}
        if self.session_id:
            headers["X-Agent-Session"] = self.session_id
        data: bytes | None = None
        if raw_body is not None:
            data = raw_body
        elif body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json;charset=utf-8"
        if extra_headers:
            headers.update(extra_headers)
        if auth:
            if not self.token:
                self.login()
            headers["Authorization"] = f"Bearer {self.token}"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout or self.timeout) as response:
                status = response.status
                resp_headers = response.headers
                raw = response.read()
        except urllib.error.HTTPError as exc:
            status = exc.code
            resp_headers = exc.headers
            raw = exc.read()
        except Exception as exc:  # noqa: BLE001
            raise ECreateError("network", f"{method} {path} 请求失败: {exc}") from exc
        text = raw.decode("utf-8-sig", errors="replace")
        obj: Any = None
        if text.strip():
            try:
                obj = json.loads(text)
            except ValueError:
                obj = None
        if status == 401 and auth and retry_401:
            self.token = None
            self.login()
            return self._open(
                method,
                path,
                params=params,
                body=body,
                raw_body=raw_body,
                extra_headers=extra_headers,
                auth=auth,
                timeout=timeout,
                retry_401=False,
                allow_text=allow_text,
                absolute=absolute,
            )
        if status == 429:
            retry_after: float | None = None
            try:
                retry_after = float(resp_headers.get("Retry-After")) if resp_headers else None
            except (TypeError, ValueError):
                retry_after = None
            msg = obj.get("msg") if isinstance(obj, dict) else ""
            raise ECreateError(
                "rate_limit",
                f"{method} {path} HTTP 429（请求过于频繁）: {msg or '请稍后再试'}",
                {"retryAfter": retry_after},
            )
        if status >= 400:
            msg = ""
            detail: Any = None
            if isinstance(obj, dict):
                msg = str(obj.get("msg") or obj.get("message") or "")
                detail = obj.get("detail")
            raise ECreateError(
                "http",
                f"{method} {path} HTTP {status}: {msg or detail or text[:200]}",
                {"status": status, "response": obj if obj is not None else text[:500]},
            )
        if obj is not None:
            return status, obj, resp_headers
        if allow_text:
            return status, {"_raw_text": text}, resp_headers
        raise ECreateError("network", f"{method} {path} 返回非 JSON（HTTP {status}）: {text[:200]}")

    def request(
        self,
        method: str,
        path: str,
        params: dict[str, Any] | None = None,
        body: Any = None,
        *,
        timeout: int | None = None,
    ) -> dict[str, Any]:
        _, obj, _ = self._open(method, path, params=params, body=body, timeout=timeout)
        if not isinstance(obj, dict):
            raise ECreateError("api", f"{method} {path} 返回格式异常")
        code = obj.get("code")
        if obj.get("success") is False or code not in (200, "200", 0, "0", None):
            raise ECreateError(
                "api",
                f"{method} {path} 失败: {obj.get('msg') or obj.get('message') or code}",
                {"code": code},
            )
        return obj

    # ------------------------------------------------------------------ 登录
    def login(self) -> None:
        """POST /agent/login 换取 JWT（只放内存）。失败只抛错，不循环重试。"""
        if not self.username or not self.password:
            raise ECreateError("login", "缺少易创账号密码：请配置 EC_USERNAME / EC_PASSWORD")
        body = {"username": self.username, "password": self.password, "rememberMe": True}
        obj: Any = None
        for attempt in range(LOGIN_RATE_LIMIT_RETRIES + 1):
            try:
                _, obj, _ = self._open(
                    "POST", "/agent/login", body=body, auth=False, retry_401=False, timeout=15
                )
                break
            except ECreateError as exc:
                if exc.stage == "rate_limit" and attempt < LOGIN_RATE_LIMIT_RETRIES:
                    wait = (exc.details or {}).get("retryAfter") or 10
                    time.sleep(max(1.0, min(float(wait), 60.0)))
                    continue
                raise
        if not isinstance(obj, dict):
            raise ECreateError("login", "登录接口返回格式异常")
        token = obj.get("token")
        if not token and isinstance(obj.get("data"), dict):
            token = obj["data"].get("token")
        if obj.get("success") is False or not token:
            raise ECreateError(
                "login",
                f"登录失败：{obj.get('msg') or '未返回 token'}",
                {"code": obj.get("code")},
            )
        self.token = str(token)

    # ------------------------------------------------------------------ 当前用户
    def get_me(self) -> dict[str, Any]:
        return self.request("GET", "/getInfo")

    # ------------------------------------------------------------------ MCP
    def mcp_call(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        request_id: int = 1,
        timeout: int = 120,
    ) -> dict[str, Any]:
        payload = {
            "jsonrpc": "2.0",
            "id": request_id,
            "method": method,
            "params": params or {},
        }
        _, obj, _ = self._open(
            "POST",
            "/mcp",
            body=payload,
            extra_headers={"Accept": MCP_ACCEPT, "Content-Type": "application/json"},
            timeout=timeout,
            allow_text=True,
        )
        if isinstance(obj, dict) and "_raw_text" in obj:
            text = str(obj.get("_raw_text") or "")
            event_obj: Any = None
            for line in text.splitlines():
                line = line.strip()
                if not line.startswith("data:"):
                    continue
                candidate = line[5:].strip()
                if not candidate:
                    continue
                try:
                    event_obj = json.loads(candidate)
                except ValueError:
                    continue
            if event_obj is None:
                raise ECreateError("mcp", f"MCP 返回非 JSON: {text[:200]}")
            obj = event_obj
        if not isinstance(obj, dict):
            raise ECreateError("mcp", "MCP 返回格式异常")
        if obj.get("error"):
            err = obj["error"]
            msg = err.get("message") if isinstance(err, dict) else str(err)
            raise ECreateError("mcp", f"MCP 调用失败: {msg}", err)
        result = obj.get("result")
        return result if isinstance(result, dict) else {}

    def mcp_tools_list(self) -> list[dict[str, Any]]:
        result = self.mcp_call("tools/list", {})
        tools = result.get("tools") or []
        return [item for item in tools if isinstance(item, dict)]

    def mcp_tool_call(
        self,
        name: str,
        arguments: dict[str, Any] | None = None,
        *,
        request_id: int = 2,
        timeout: int = 120,
    ) -> dict[str, Any]:
        result = self.mcp_call(
            "tools/call",
            {"name": name, "arguments": arguments or {}},
            request_id=request_id,
            timeout=timeout,
        )
        if result.get("isError"):
            blocks = parse_mcp_content(result)
            msg = "; ".join(str(item)[:300] for item in blocks) or f"工具 {name} 执行失败"
            raise ECreateError("mcp", msg, result)
        return result

    def mcp_tool_blocks(
        self,
        name: str,
        arguments: dict[str, Any] | None = None,
        *,
        timeout: int = 120,
    ) -> list[Any]:
        return parse_mcp_content(self.mcp_tool_call(name, arguments, timeout=timeout))

    # ------------------------------------------------------------------ 标签 / 团队
    def get_tag_tree(self) -> list[dict[str, Any]]:
        obj = self.request("GET", "/system/tag/tree")
        data = obj.get("data")
        if isinstance(data, list):
            return [item for item in data if isinstance(item, dict)]
        rows = obj.get("rows")
        return [item for item in rows if isinstance(item, dict)] if isinstance(rows, list) else []

    def resolve_tag_ids(self, names: Iterable[str]) -> tuple[list[int], list[str]]:
        """按标签名从标签树解析叶子标签 id（同名优先取叶子节点）。返回 (ids, missing_names)。"""
        wanted = [str(name).strip() for name in names or [] if str(name).strip()]
        if not wanted:
            return [], []
        found: dict[str, list[tuple[bool, str]]] = {}
        for node in iter_tree_nodes(self.get_tag_tree()):
            label = str(node.get("label") or node.get("tagName") or "").strip()
            if label not in wanted or node.get("id") is None:
                continue
            is_leaf = not (node.get("children") or [])
            found.setdefault(label, []).append((is_leaf, str(node.get("id"))))
        ids: list[int] = []
        missing: list[str] = []
        for name in wanted:
            candidates = found.get(name) or []
            if not candidates:
                missing.append(name)
                continue
            candidates.sort(key=lambda item: (not item[0],))
            tag_id = int(candidates[0][1])
            if tag_id not in ids:
                ids.append(tag_id)
        return ids, missing

    def list_team_options(self) -> list[dict[str, Any]]:
        obj = self.request("GET", "/system/team/teamOptions")
        data = obj.get("data")
        if isinstance(data, list):
            return [item for item in data if isinstance(item, dict)]
        rows = obj.get("rows")
        return [item for item in rows if isinstance(item, dict)] if isinstance(rows, list) else []

    # ------------------------------------------------------------------ 虚拟目录
    def get_dir_tree(self, recycle: bool = False) -> dict[str, Any]:
        obj = self.request(
            "GET", "/material/dir/tree", params={"recycle": "true"} if recycle else None
        )
        data = obj.get("data") or {}
        return {
            "totalCount": data.get("totalCount", 0) if isinstance(data, dict) else 0,
            "nodes": (data.get("nodes") or []) if isinstance(data, dict) else [],
        }

    def _find_owner_node(
        self, nodes: list[dict[str, Any]], team_ids: list[int] | None
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        flat = list(iter_tree_nodes(nodes))
        if team_ids:
            if len(team_ids) > 1:
                raise ECreateError("directory", "虚拟目录只能归属一个团队（teamIds 只能传 1 个）")
            team_id = str(team_ids[0])
            for node in flat:
                if (
                    node.get("materialId") is None
                    and str(node.get("ownerType") or "") == "team"
                    and str(node.get("ownerId")) == team_id
                ):
                    return node, {"type": "team", "id": team_id}
            raise ECreateError(
                "directory",
                f"团队 {team_id} 不在当前账号可见的素材库目录树中（可用 teams 命令查看可用团队）",
            )
        me = self.get_me()
        user = me.get("user") if isinstance(me.get("user"), dict) else {}
        user_id = str(user.get("userId") or "")
        if not user_id:
            raise ECreateError("directory", "无法从 /getInfo 解析当前用户 userId")
        for node in flat:
            if (
                node.get("materialId") is None
                and str(node.get("ownerType") or "") == "personal"
                and str(node.get("ownerId")) == user_id
            ):
                return node, {"type": "personal", "id": user_id}
        raise ECreateError("directory", f"素材库目录树中找不到当前用户的个人素材分区（userId={user_id}）")

    def ensure_dir_path(
        self,
        parts: Iterable[str],
        *,
        team_ids: list[int] | None = None,
        tenant_id: int | None = None,
        create: bool = True,
    ) -> dict[str, Any]:
        """在当前账号的个人/团队根下逐级确保目录存在，返回 {dirId, path, trail, owner}。"""
        names = [str(part).strip() for part in parts or [] if str(part).strip()]
        if not names:
            raise ECreateError("directory", "目录路径为空")
        team_list = [int(item) for item in (team_ids or []) if str(item).strip()]
        tree = self.get_dir_tree()
        owner_node, owner = self._find_owner_node(tree.get("nodes") or [], team_list or None)
        current = owner_node
        parent_id: int | None = None
        trail: list[dict[str, str]] = []
        for index, name in enumerate(names):
            children = current.get("children")
            if not isinstance(children, list):
                children = []
                current["children"] = children
            child = next(
                (
                    item
                    for item in children
                    if isinstance(item, dict)
                    and item.get("materialId") is not None
                    and str(item.get("name") or "") == name
                ),
                None,
            )
            if child is None:
                if not create:
                    raise ECreateError("verify", f"素材库目录不存在: {'/'.join(names[: index + 1])}")
                body: dict[str, Any] = {"name": name}
                if parent_id is not None:
                    body["parentId"] = parent_id
                if team_list:
                    body["teamIds"] = team_list
                if tenant_id is not None:
                    body["tenantId"] = int(tenant_id)
                obj = self.request("POST", "/material/dir", body=body)
                data = obj.get("data") or {}
                dir_id = str(data.get("dirId") or "") if isinstance(data, dict) else ""
                if not dir_id:
                    raise ECreateError("directory", f"新建目录失败 {name!r}: {obj.get('msg') or '未返回 dirId'}")
                child = {
                    "id": dir_id,
                    "name": name,
                    "materialId": dir_id,
                    "ownerType": owner["type"],
                    "ownerId": owner["id"],
                    "children": [],
                }
                children.append(child)
            dir_id = str(child.get("materialId"))
            parent_id = int(dir_id)
            trail.append({"name": name, "dirId": dir_id})
            current = child
        return {
            "dirId": str(parent_id),
            "path": "/".join(names),
            "trail": trail,
            "owner": owner,
            "teamIds": team_list,
        }

    # ------------------------------------------------------------------ 素材查询
    def list_materials(
        self,
        *,
        dir_id: Any = None,
        material_type: str | None = None,
        name: str | None = None,
        page_size: int = 100,
        max_pages: int = 50,
    ) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        page = 1
        while page <= max_pages:
            params: dict[str, Any] = {"pageNum": page, "pageSize": page_size}
            if dir_id is not None:
                params["dirId"] = str(dir_id)
            if material_type:
                params["materialType"] = material_type
            if name:
                params["name"] = name
            obj = self.request("GET", "/material/list", params=params)
            data = obj.get("data") or {}
            if not isinstance(data, dict):
                break
            batch = [item for item in (data.get("rows") or []) if isinstance(item, dict)]
            rows.extend(batch)
            total = int(data.get("total") or 0)
            has_next = data.get("hasNext")
            if (
                not batch
                or len(batch) < page_size
                or has_next is False
                or (total and len(rows) >= total)
            ):
                break
            page += 1
        return rows

    def get_material(self, material_id: Any) -> dict[str, Any]:
        obj = self.request("GET", f"/material/{int(str(material_id))}")
        data = obj.get("data")
        if not isinstance(data, dict):
            raise ECreateError("material", f"素材 {material_id} 详情返回格式异常")
        return data

    # ------------------------------------------------------------------ 素材上传
    def check_duplicates(
        self,
        content_md5: str,
        *,
        tenant_id: int | None = None,
        page_num: int = 1,
        page_size: int = 20,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "contentMd5": content_md5,
            "pageNum": page_num,
            "pageSize": page_size,
        }
        if tenant_id is not None:
            body["tenantId"] = int(tenant_id)
        obj = self.request("POST", "/material/upload/check-duplicates", body=body)
        data = obj.get("data")
        return data if isinstance(data, dict) else {}

    def init_upload(
        self,
        *,
        name: str,
        size: int,
        dir_id: Any = None,
        drama_name: str | None = None,
        episode: int | None = None,
        team_ids: list[int] | None = None,
        tag_ids: list[int] | None = None,
        tenant_id: int | None = None,
        content_md5: str | None = None,
        material_id: Any = None,
        confirmed_duplicate: bool = False,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"name": name, "size": int(size)}
        if tenant_id is not None:
            body["tenantId"] = int(tenant_id)
        if team_ids:
            body["teamIds"] = [int(item) for item in team_ids]
        if tag_ids:
            body["tagIds"] = [int(item) for item in tag_ids]
        if material_id is not None:
            body["materialId"] = int(str(material_id))
        if drama_name:
            body["dramaName"] = str(drama_name)
        if episode is not None:
            body["episode"] = int(episode)
        if dir_id is not None:
            body["dirId"] = int(str(dir_id))
        if content_md5:
            body["contentMd5"] = content_md5
        if confirmed_duplicate:
            body["confirmedDuplicate"] = True
        obj = self.request("POST", "/material/upload/init", body=body, timeout=120)
        data = obj.get("data")
        if not isinstance(data, dict) or not data.get("materialId"):
            raise ECreateError("upload", f"初始化上传未返回 materialId: {obj.get('msg') or ''}")
        return data

    def upload_part(
        self,
        material_id: Any,
        part_number: int,
        content: bytes,
        *,
        filename: str = "part.bin",
        timeout: int = 300,
    ) -> dict[str, Any]:
        boundary = f"----ecreate-agent-{uuid.uuid4().hex}"
        head = (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="materialId"\r\n\r\n{int(str(material_id))}\r\n'
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="partNumber"\r\n\r\n{int(part_number)}\r\n'
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'
            "Content-Type: application/octet-stream\r\n\r\n"
        ).encode("utf-8")
        tail = f"\r\n--{boundary}--\r\n".encode("utf-8")
        raw_body = head + content + tail
        _, obj, _ = self._open(
            "POST",
            "/material/upload/part",
            raw_body=raw_body,
            extra_headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
            timeout=timeout,
        )
        if not isinstance(obj, dict):
            raise ECreateError("upload_part", "分片上传返回格式异常")
        code = obj.get("code")
        if obj.get("success") is False or code not in (200, "200", 0, "0", None):
            raise ECreateError(
                "upload_part",
                f"分片 {part_number} 上传失败: {obj.get('msg') or code}",
                {"code": code},
            )
        data = obj.get("data")
        return data if isinstance(data, dict) else {}

    def complete_upload(self, material_id: Any) -> dict[str, Any]:
        obj = self.request(
            "POST",
            "/material/upload/complete",
            body={"materialId": int(str(material_id))},
            timeout=300,
        )
        data = obj.get("data")
        return data if isinstance(data, dict) else {}

    def get_upload_status(self, material_id: Any) -> dict[str, Any]:
        obj = self.request("GET", f"/material/upload/{int(str(material_id))}")
        data = obj.get("data")
        return data if isinstance(data, dict) else {}

    def abort_upload(self, material_id: Any) -> None:
        """放弃上传并清理 OBS 已传分片（best effort，不掩盖原始错误）。"""
        try:
            self.request(
                "POST",
                "/material/upload/abort",
                body={"materialId": int(str(material_id))},
                timeout=60,
            )
        except Exception:  # noqa: BLE001
            pass

    def upload_file(
        self,
        path: str | os.PathLike[str],
        *,
        dir_id: Any = None,
        drama_name: str | None = None,
        episode: int | None = None,
        team_ids: list[int] | None = None,
        tag_ids: list[int] | None = None,
        tenant_id: int | None = None,
        timeout_seconds: int = 600,
        part_retries: int = 2,
    ) -> dict[str, Any]:
        """分片上传一个本地文件到易创素材库，返回上传结果（含 materialId）。"""
        local_path = Path(path)
        if not local_path.is_file():
            raise ECreateError("upload", f"本地文件不存在: {local_path}")
        size = local_path.stat().st_size
        if size <= 0:
            raise ECreateError("upload", f"本地文件为空: {local_path}")
        md5 = file_md5(local_path)
        session = self.init_upload(
            name=local_path.name,
            size=size,
            dir_id=dir_id,
            drama_name=drama_name,
            episode=episode,
            team_ids=team_ids,
            tag_ids=tag_ids,
            tenant_id=tenant_id,
            content_md5=md5,
        )
        material_id = str(session.get("materialId"))
        try:
            part_size = int(session.get("partSize") or 0)
            if part_size <= 0:
                raise ECreateError("upload", f"上传会话缺少 partSize: {session}")
            uploaded_parts = {int(item) for item in (session.get("uploadedParts") or [])}
            part_count = (size + part_size - 1) // part_size
            with local_path.open("rb") as handle:
                for part_no in range(1, part_count + 1):
                    if part_no in uploaded_parts:
                        continue
                    offset = (part_no - 1) * part_size
                    handle.seek(offset)
                    chunk = handle.read(min(part_size, size - offset))
                    if not chunk:
                        raise ECreateError("upload", f"分片 {part_no} 读取为空 (offset={offset})")
                    attempt = 0
                    while True:
                        try:
                            self.upload_part(material_id, part_no, chunk, filename=local_path.name)
                            break
                        except ECreateError as exc:
                            attempt += 1
                            if attempt > part_retries or exc.stage in {"auth", "login", "rate_limit"}:
                                raise
                            time.sleep(2 * attempt)
            self.complete_upload(material_id)
        except Exception:
            self.abort_upload(material_id)
            raise
        return {
            "materialId": material_id,
            "name": local_path.name,
            "size": size,
            "episode": episode,
            "dramaName": drama_name,
            "contentMd5": md5,
            "partCount": part_count,
            "resumedParts": sorted(uploaded_parts),
        }

    def verify_material(
        self,
        material_id: Any,
        *,
        expected_name: str | None = None,
        expected_size: int | None = None,
        expected_dir_id: Any = None,
        expected_episode: int | None = None,
        expected_drama_name: str | None = None,
    ) -> dict[str, Any]:
        """上传后核验素材详情：名称/大小/目录/集数/剧名。"""
        data = self.get_material(material_id)
        problems: list[str] = []
        if expected_name is not None and str(data.get("name") or "") != str(expected_name):
            problems.append(f"name={data.get('name')!r}")
        if expected_size is not None:
            try:
                actual_size = int(float(str(data.get("fileSize"))))
            except (TypeError, ValueError):
                actual_size = -1
            if actual_size != int(expected_size):
                problems.append(f"fileSize={data.get('fileSize')!r}!={expected_size}")
        if expected_dir_id is not None and str(data.get("dirId")) != str(expected_dir_id):
            problems.append(f"dirId={data.get('dirId')!r}!={expected_dir_id}")
        if expected_episode is not None:
            try:
                actual_episode = int(data.get("episode"))
            except (TypeError, ValueError):
                actual_episode = None
            if actual_episode != int(expected_episode):
                problems.append(f"episode={data.get('episode')!r}!={expected_episode}")
        if expected_drama_name is not None and str(data.get("dramaName") or "") != str(expected_drama_name):
            problems.append(f"dramaName={data.get('dramaName')!r}!={expected_drama_name!r}")
        if problems:
            raise ECreateError(
                "verify",
                f"素材 {material_id} 上传后核验失败: " + "; ".join(problems),
            )
        return data
