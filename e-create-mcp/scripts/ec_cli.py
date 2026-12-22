"""易创通用命令行（e-create-mcp 技能）。

所有子命令输出 JSON；不打印密码与 JWT。

示例：
  python -X utf8 ec_cli.py check
  python -X utf8 ec_cli.py mcp tools --filter material
  python -X utf8 ec_cli.py mcp describe get_material_list
  python -X utf8 ec_cli.py mcp call get_material_list --args '{"pageNum":1,"pageSize":5}'
  python -X utf8 ec_cli.py dir tree --summary
  python -X utf8 ec_cli.py dir ensure "网眼/261221/剧目名/国外"
  python -X utf8 ec_cli.py material list --dir-id 123 --page-size 50
  python -X utf8 ec_cli.py material get 456
  python -X utf8 ec_cli.py tags
  python -X utf8 ec_cli.py teams
  python -X utf8 ec_cli.py upload "D:\\path\\file.mp4" --dir-path "网眼/261221/剧目名/国外" --episode 1 --drama-name "剧名" --tag-name 原片
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from ecreate_client import (  # noqa: E402
    DEFAULT_BASE,
    ECreateClient,
    ECreateError,
    iter_tree_nodes,
    load_credentials,
)


def dump(value: Any) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2))


def build_client(args: argparse.Namespace) -> ECreateClient:
    base, username, password = load_credentials(
        {"ecreate": {"base_url": args.base, "credentials_file": args.env_file}},
    )
    client = ECreateClient(base_url=base, username=username, password=password)
    client.login()
    return client


def cmd_check(args: argparse.Namespace) -> int:
    client = build_client(args)
    me = client.get_me()
    user = me.get("user") if isinstance(me.get("user"), dict) else {}
    tree = client.get_dir_tree()
    nodes = tree.get("nodes") or []
    teams = client.list_team_options()
    dump(
        {
            "ok": True,
            "base": client.base,
            "login": "ok (JWT kept in memory, not printed)",
            "user": {
                "userId": user.get("userId"),
                "userName": user.get("userName"),
                "nickName": user.get("nickName"),
                "tenantId": me.get("tenantId") or user.get("tenantId"),
                "roleLevel": me.get("roleLevel") or user.get("roleLevel"),
            },
            "dirTree": {
                "topNodes": len(nodes),
                "totalCount": tree.get("totalCount"),
                "owners": [
                    {
                        "ownerType": node.get("ownerType"),
                        "ownerId": node.get("ownerId"),
                        "name": node.get("name"),
                    }
                    for node in iter_tree_nodes(nodes)
                    if node.get("materialId") is None and node.get("ownerType") in {"personal", "team"}
                ],
            },
            "teams": [
                {"teamId": item.get("teamId"), "teamName": item.get("teamName")}
                for item in teams
            ],
        }
    )
    return 0


def cmd_mcp(args: argparse.Namespace) -> int:
    client = build_client(args)
    if args.mcp_cmd == "tools":
        tools = client.mcp_tools_list()
        names = [str(item.get("name") or "") for item in tools]
        if args.filter:
            names = [name for name in names if args.filter.lower() in name.lower()]
        dump({"ok": True, "count": len(names), "total": len(tools), "tools": names})
        return 0
    if args.mcp_cmd == "describe":
        for item in client.mcp_tools_list():
            if item.get("name") == args.tool:
                dump({"ok": True, "tool": item})
                return 0
        raise ECreateError("mcp", f"工具不存在: {args.tool}")
    if args.mcp_cmd == "call":
        arguments: dict[str, Any] = {}
        if args.args_file:
            arguments = json.loads(Path(args.args_file).read_text(encoding="utf-8-sig"))
        elif args.args:
            arguments = json.loads(args.args)
        blocks = client.mcp_tool_blocks(args.tool, arguments, timeout=args.timeout)
        dump({"ok": True, "tool": args.tool, "count": len(blocks), "content": blocks})
        return 0
    raise ECreateError("cli", "未知 mcp 子命令")


def cmd_dir(args: argparse.Namespace) -> int:
    client = build_client(args)
    if args.dir_cmd == "tree":
        tree = client.get_dir_tree()
        nodes = tree.get("nodes") or []
        if args.summary:
            dump(
                {
                    "ok": True,
                    "totalCount": tree.get("totalCount"),
                    "nodes": [
                        {
                            "id": node.get("id"),
                            "name": node.get("name"),
                            "ownerType": node.get("ownerType"),
                            "ownerId": node.get("ownerId"),
                            "materialId": node.get("materialId"),
                            "children": len(node.get("children") or []),
                        }
                        for node in iter_tree_nodes(nodes)
                    ],
                }
            )
        else:
            dump({"ok": True, "tree": tree})
        return 0
    if args.dir_cmd == "ensure":
        parts = [part for part in args.path.replace("\\", "/").split("/") if part]
        result = client.ensure_dir_path(
            parts,
            team_ids=args.team_id or [],
            tenant_id=args.tenant_id,
            create=not args.no_create,
        )
        dump({"ok": True, **result})
        return 0
    raise ECreateError("cli", "未知 dir 子命令")


def cmd_material(args: argparse.Namespace) -> int:
    client = build_client(args)
    if args.material_cmd == "list":
        rows = client.list_materials(
            dir_id=args.dir_id,
            material_type=args.material_type,
            name=args.name,
            page_size=args.page_size,
        )
        dump(
            {
                "ok": True,
                "count": len(rows),
                "rows": [
                    {
                        "materialId": row.get("materialId"),
                        "name": row.get("name"),
                        "fileSize": row.get("fileSize"),
                        "episode": row.get("episode"),
                        "dramaName": row.get("dramaName"),
                        "dirId": row.get("dirId"),
                        "dirPath": row.get("dirPath"),
                        "materialType": row.get("materialType"),
                    }
                    for row in rows
                ],
            }
        )
        return 0
    if args.material_cmd == "get":
        dump({"ok": True, "material": client.get_material(args.material_id)})
        return 0
    raise ECreateError("cli", "未知 material 子命令")


def cmd_tags(args: argparse.Namespace) -> int:
    client = build_client(args)
    tree = client.get_tag_tree()
    dump(
        {
            "ok": True,
            "tags": [
                {
                    "id": node.get("id"),
                    "label": node.get("label"),
                    "parentId": node.get("parentId"),
                    "leaf": not (node.get("children") or []),
                }
                for node in iter_tree_nodes(tree)
            ],
        }
    )
    return 0


def cmd_teams(args: argparse.Namespace) -> int:
    client = build_client(args)
    dump({"ok": True, "teams": client.list_team_options()})
    return 0


def cmd_upload(args: argparse.Namespace) -> int:
    client = build_client(args)
    dir_id = args.dir_id
    dir_info: dict[str, Any] = {}
    if not dir_id:
        if not args.dir_path:
            raise ECreateError("cli", "需要 --dir-id 或 --dir-path")
        parts = [part for part in args.dir_path.replace("\\", "/").split("/") if part]
        dir_info = client.ensure_dir_path(
            parts, team_ids=args.team_id or [], tenant_id=args.tenant_id
        )
        dir_id = dir_info["dirId"]
    tag_ids: list[int] = []
    missing_tags: list[str] = []
    if args.tag_name:
        tag_ids, missing_tags = client.resolve_tag_ids(args.tag_name)
    result = client.upload_file(
        args.file,
        dir_id=dir_id,
        drama_name=args.drama_name,
        episode=args.episode,
        team_ids=args.team_id or None,
        tag_ids=tag_ids or None,
        tenant_id=args.tenant_id,
        timeout_seconds=args.timeout,
    )
    verified = client.verify_material(
        result["materialId"],
        expected_name=result["name"],
        expected_size=result["size"],
        expected_dir_id=dir_id,
        expected_episode=args.episode,
        expected_drama_name=args.drama_name,
    )
    dump(
        {
            "ok": True,
            "upload": result,
            "dir": dir_info,
            "tagIds": tag_ids,
            "missingTagNames": missing_tags,
            "verified": {
                "materialId": verified.get("materialId"),
                "name": verified.get("name"),
                "fileSize": verified.get("fileSize"),
                "dirId": verified.get("dirId"),
                "episode": verified.get("episode"),
                "dramaName": verified.get("dramaName"),
            },
        }
    )
    return 0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="易创通用 CLI（e-create-mcp 技能）")
    parser.add_argument("--base", default="", help=f"易创 Base URL（默认环境变量 EC_BASE / .env / {DEFAULT_BASE}）")
    parser.add_argument("--env-file", default="", help="凭据 .env 文件（默认技能 assets/tools/易创/.env）")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("check", help="登录并输出当前用户、目录树归属节点、可用团队")

    mcp = sub.add_parser("mcp", help="调用易创 MCP（tools/list、describe、call）")
    mcp_sub = mcp.add_subparsers(dest="mcp_cmd", required=True)
    mcp_tools = mcp_sub.add_parser("tools")
    mcp_tools.add_argument("--filter", default="", help="按工具名子串过滤")
    mcp_desc = mcp_sub.add_parser("describe")
    mcp_desc.add_argument("tool")
    mcp_call = mcp_sub.add_parser("call")
    mcp_call.add_argument("tool")
    mcp_call.add_argument("--args", default="", help="JSON 字符串参数")
    mcp_call.add_argument("--args-file", default="", help="JSON 参数文件")
    mcp_call.add_argument("--timeout", type=int, default=120)

    directory = sub.add_parser("dir", help="素材库虚拟目录")
    dir_sub = directory.add_subparsers(dest="dir_cmd", required=True)
    dir_tree = dir_sub.add_parser("tree")
    dir_tree.add_argument("--summary", action="store_true", help="只输出扁平节点摘要")
    dir_ensure = dir_sub.add_parser("ensure")
    dir_ensure.add_argument("path", help="目录路径，如 网眼/261221/剧目/国外")
    dir_ensure.add_argument("--team-id", action="append", type=int, help="归属团队（不传=个人目录）")
    dir_ensure.add_argument("--tenant-id", type=int)
    dir_ensure.add_argument("--no-create", action="store_true", help="只查找不创建")

    material = sub.add_parser("material", help="素材查询")
    material_sub = material.add_subparsers(dest="material_cmd", required=True)
    material_list = material_sub.add_parser("list")
    material_list.add_argument("--dir-id", help="目录 ID（递归包含子目录）")
    material_list.add_argument("--name", help="名称关键字")
    material_list.add_argument("--material-type", help="素材类型（如 video）")
    material_list.add_argument("--page-size", type=int, default=100)
    material_get = material_sub.add_parser("get")
    material_get.add_argument("material_id")

    sub.add_parser("tags", help="输出标签树（扁平）")
    sub.add_parser("teams", help="输出当前账号可见团队")

    upload = sub.add_parser("upload", help="分片上传一个本地文件并核验")
    upload.add_argument("file")
    upload.add_argument("--dir-id")
    upload.add_argument("--dir-path")
    upload.add_argument("--drama-name")
    upload.add_argument("--episode", type=int)
    upload.add_argument("--team-id", action="append", type=int)
    upload.add_argument("--tag-name", action="append", help="标签名（可重复；解析叶子标签）")
    upload.add_argument("--tenant-id", type=int)
    upload.add_argument("--timeout", type=int, default=600)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    try:
        if args.cmd == "check":
            return cmd_check(args)
        if args.cmd == "mcp":
            return cmd_mcp(args)
        if args.cmd == "dir":
            return cmd_dir(args)
        if args.cmd == "material":
            return cmd_material(args)
        if args.cmd == "tags":
            return cmd_tags(args)
        if args.cmd == "teams":
            return cmd_teams(args)
        if args.cmd == "upload":
            return cmd_upload(args)
        raise ECreateError("cli", f"未知命令: {args.cmd}")
    except ECreateError as error:
        dump({"ok": False, "stage": error.stage, "error": error.message})
        return 1
    except Exception as error:  # noqa: BLE001
        dump({"ok": False, "stage": "unexpected", "error": str(error)})
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
