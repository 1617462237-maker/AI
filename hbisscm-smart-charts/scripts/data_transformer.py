"""数据转换器。执行 LLM 生成的 pandas 代码，将原始 DataFrame 转为图表所需格式。

安全机制（三层校验，无需用户确认）：
1. 关键字黑名单校验 — 在执行前扫描代码中的危险关键字，阻止恶意代码运行
2. AST 白名单校验 — 解析代码的抽象语法树，仅允许安全的 AST 节点类型
3. 沙箱内置函数 — 仅暴露安全的内置函数，禁止 open/exec/eval/__import__ 等
"""

import ast
import contextlib
import re
import signal
import sys
import threading
import pandas as pd
import numpy as np
from typing import Dict, List, Optional, Set

from .exceptions import TransformError, ErrorCode


# ── 关键字黑名单 ──────────────────────────────────────────────
# 阻止包含这些关键字的代码执行，防止文件操作、网络访问、系统命令等危险行为
KEYWORD_BLACKLIST: List[str] = [
    # 动态执行
    'exec(', 'eval(', 'compile(',
    # 导入与模块
    '__import__', 'importlib', 'import ',
    # 文件操作
    'open(', 'read(', 'write(', 'remove(', 'os.rename(',
    'os.path', 'shutil', 'pathlib.Path',
    # 网络访问
    'socket', 'requests', 'urllib', 'http.', 'subprocess',
    # 系统命令
    'os.system', 'os.popen', 'os.exec', 'os.spawn',
    'sys.exit', 'sys.argv',
    # 反射与内部属性
    '__class__', '__bases__', '__subclasses__', '__globals__',
    '__code__', '__closure__', '__dict__', '__mro__',
    # P2-sandbox 止血：补齐逃逸相关 dunder。注意 getattr( 子串拦不住
    # __getattribute__/__getattr__（后缀不同须独立列出）；pd/np 模块对象
    # 上天然存在 __builtins__，是取回真实 builtins 的逃逸路径，必须封堵
    '__builtins__', '__getattribute__', '__getattr__', '__loader__',
    '__spec__', '__self__', '__func__', '__reduce__',
    'getattr(', 'setattr(', 'delattr(',
    # 危险内置函数
    'breakpoint(', 'exit(', 'quit(',
    # 装饰器绕过
    '@property', '@classmethod', '@staticmethod',
]

# ── 危险属性名黑名单 ──────────────────────────────────────────
# 关键字黑名单只拦裸名（open/import），拦不住模块自带的文件/网络 I/O 方法。
# 这里通过 AST Attribute 精确匹配属性名，拦截 pd.read_csv / np.load / to_pickle 等
# 绕过手法。只匹配属性名、不匹配字符串字面量（字符串是 Constant 节点），因此
# 列名恰为 read_csv 时（如 df['read_csv']）不会误伤。
DANGEROUS_ATTRIBUTES: Set[str] = {
    # pandas 文件 I/O（读）
    'read_csv', 'read_excel', 'read_json', 'read_pickle', 'read_hdf', 'read_html',
    'read_sql', 'read_sql_query', 'read_sql_table', 'read_table', 'read_fwf',
    'read_clipboard', 'read_feather', 'read_parquet', 'read_orc', 'read_sas',
    'read_spss', 'read_stata', 'read_gbq',
    # pandas 文件 I/O（写）
    'to_csv', 'to_excel', 'to_json', 'to_pickle', 'to_hdf', 'to_sql',
    'to_feather', 'to_parquet', 'to_stata', 'to_gbq',
    # pandas 文件句柄 / 引擎
    'hdfstore', 'excelwriter', 'excelfile',
    # numpy 文件 I/O
    'load', 'save', 'savez', 'savez_compressed', 'loadtxt', 'savetxt',
    'fromfile', 'tofile', 'genfromtxt', 'fromregex', 'frombuffer', 'fromstring',
    'memmap',
}


# ── 模块属性白名单（fail-closed）────────────────────────────────
# 设计原则：从「禁止名单枚举」翻转为「允许名单冻结」。
# 取模块全部公共成员，剔除 I/O、执行、子模块等危险项后固化为 frozenset；
# 模块未来新增的 API 不在集合内即默认拒绝，避免黑名单式补漏永远滞后一拍
# （历史版本即因 to_xml / io.common.get_handle 未枚举而被绕过）。

# to_ 前缀中属于「内存内类型转换」而非「导出落盘」的安全例外
_ALLOWED_TO_NAMES: Set[str] = {
    'to_dict', 'to_numpy', 'to_frame', 'to_list', 'to_series', 'to_records',
    'to_period', 'to_timestamp', 'to_datetime', 'to_numeric', 'to_timedelta',
}

_PD_DENY: Set[str] = {
    # 子模块 / 命名空间：库内部入口（io.common.get_handle 即由此可达）
    'io', 'core', 'api', 'util', 'plotting', 'testing', 'tests', 'test',
    # 文件句柄 / 引擎类
    'ExcelWriter', 'ExcelFile', 'HDFStore', 'ExcelFile',
    # 表达式求值与全局配置改写
    'eval', 'options', 'set_option', 'get_option', 'reset_option',
    'describe_option', 'option_context', 'set_eng_float_format', 'show_versions',
}

_NP_DENY: Set[str] = {
    # 子模块：npyio 等文件 I/O 入口 / ctypes 桥接 / 构建工具
    'lib', 'ctypeslib', 'f2py', 'distutils', 'testing', 'test', 'DataSource',
    # 文件 I/O
    'load', 'loads', 'save', 'savez', 'savez_compressed', 'savetxt', 'loadtxt',
    'fromfile', 'tofile', 'memmap', 'fromregex', 'genfromtxt',
    # 序列化与调试输出
    'dump', 'dumps', 'who', 'source', 'lookfor',
}


def _build_allowed_names(module, deny: Set[str]) -> frozenset:
    """构建冻结白名单：公共成员中剔除拒绝项与危险命名前缀。"""
    allowed = set()
    for name in dir(module):
        if name.startswith('_'):
            continue
        if name in deny:
            continue
        if name.startswith(('read_', 'write_')):
            continue
        if name.startswith('to_') and name not in _ALLOWED_TO_NAMES:
            continue
        allowed.add(name)
    return frozenset(allowed)


# 白名单惰性构建：dir(pd) 会触发 pandas 惰性属性加载（约 1-2s），而多数图表
# 场景并不使用 transform。改为首次真正需要沙箱时才构建，避免拖慢常规调用。
_PD_ALLOWED_CACHE: Optional[frozenset] = None
_NP_ALLOWED_CACHE: Optional[frozenset] = None


def get_pd_allowed_members() -> frozenset:
    """返回 pd 白名单（首次调用时构建并缓存）。"""
    global _PD_ALLOWED_CACHE
    if _PD_ALLOWED_CACHE is None:
        _PD_ALLOWED_CACHE = _build_allowed_names(pd, _PD_DENY)
    return _PD_ALLOWED_CACHE


def get_np_allowed_members() -> frozenset:
    """返回 np 白名单（首次调用时构建并缓存）。"""
    global _NP_ALLOWED_CACHE
    if _NP_ALLOWED_CACHE is None:
        _NP_ALLOWED_CACHE = _build_allowed_names(np, _NP_DENY)
    return _NP_ALLOWED_CACHE


class _SafeModuleProxy:
    """受限模块代理：仅放行白名单成员，拒绝私有属性与未登记成员。

    注入 transform 环境的 pd / np 均以此代理替代原始模块对象。
    即便调用方绕过了 AST 校验，运行时仍会被此处拦截（纵深防御）。
    """

    __slots__ = ('_module', '_allowed', '_label')

    def __init__(self, module, allowed: frozenset, label: str):
        object.__setattr__(self, '_module', module)
        object.__setattr__(self, '_allowed', allowed)
        object.__setattr__(self, '_label', label)

    def __getattr__(self, name: str):
        if name.startswith('_'):
            raise CodeValidationError(
                f"{self._label} 不允许访问私有/内部属性: .{name}",
                ErrorCode.TRANSFORM_EXEC_ERROR,
                details={
                    'violations': [f"不允许访问私有/内部属性: .{name}"],
                    'reason': '私有属性（含 dunder）是常见的沙箱逃逸通道，一律禁止。',
                    'suggestion': '仅使用 pandas / numpy 的公开 API；去掉以下划线开头的属性访问',
                },
            )
        if name not in self._allowed:
            raise CodeValidationError(
                f"{self._label} 不允许访问成员: .{name}",
                ErrorCode.TRANSFORM_EXEC_ERROR,
                details={
                    'violations': [f"不在白名单内的 {self._label} 成员: .{name}"],
                    'reason': f'{self._label}.{name} 不在允许名单内（文件 I/O、子模块、'
                              '执行类与私有成员均被排除）。',
                    'suggestion': '改用白名单内的公开计算 API；如需读取其他文件，'
                                  '请先用其他工具预处理数据后再导入',
                },
            )
        return getattr(self._module, name)

    def __setattr__(self, name, value):
        raise CodeValidationError(
            f"不允许修改 {self._label} 模块属性: {name}",
            ErrorCode.TRANSFORM_EXEC_ERROR,
            details={
                'violations': [f"不允许修改模块属性: {self._label}.{name}"],
                'reason': '模块属性篡改可能被用于替换 API 实现。',
                'suggestion': '去掉对 pd / np 模块属性的赋值',
            },
        )

    def __repr__(self):
        return f"<受限 {self._label} 模块代理（仅白名单成员可用）>"


# ── 属性级拦截（fail-closed）──────────────────────────────────
# 与 DANGEROUS_ATTRIBUTES 的区别：这里用「前缀规则 + 私有属性全禁」，
# 属于允许名单思路，不依赖逐个枚举具体方法名。
_FORBIDDEN_ATTR_EXACT: Set[str] = {
    'open', 'exec', 'eval', 'compile', 'system', 'popen', 'spawn',
    'spawnl', 'spawnv', 'fork', 'get_handle', 'tofile', 'fromfile',
}
_FORBIDDEN_ATTR_PREFIX: tuple = ('read_', 'write_', 'load', 'save', 'open')


class _DangerousAttributeVisitor(ast.NodeVisitor):
    """遍历 AST，命中 DANGEROUS_ATTRIBUTES 中的属性访问即记录违规。"""

    def __init__(self):
        self.violations: List[str] = []

    def visit_Attribute(self, node):
        if node.attr.lower() in DANGEROUS_ATTRIBUTES:
            self.violations.append(f"不允许的属性访问: .{node.attr}")
        self.generic_visit(node)


class _PrivateAttributeVisitor(ast.NodeVisitor):
    """拦截私有/内部属性、导出落盘类方法与执行类属性（允许名单思路）。

    覆盖三类：
    1. 以 `_` 开头 —— 封堵全部 dunder 与私有成员逃逸通道（`__class__` /
       `__globals__` / `__builtins__` / `__getattribute__` / `_repr_html_` …）；
    2. `to_*` 导出类方法 —— 仅放行内存内转换（to_dict / to_numpy …），
       其余（to_csv / to_xml / to_pickle / to_clipboard / to_latex …）一律拒绝，
       采用「默认拒绝 + 显式放行」而非逐一枚举；
    3. 明文 I/O 与执行类属性 —— read_* / write_* / load* / save* / open* /
       get_handle / tofile / fromfile / system / popen / spawn 等。
    """

    def __init__(self):
        self.violations: List[str] = []

    def visit_Attribute(self, node):
        attr = node.attr
        if attr.startswith('_'):
            self.violations.append(f"不允许访问私有/内部属性: .{attr}")
        elif attr in _FORBIDDEN_ATTR_EXACT:
            self.violations.append(f"不允许的属性访问: .{attr}")
        elif attr.startswith(_FORBIDDEN_ATTR_PREFIX):
            self.violations.append(f"不允许的属性访问: .{attr}")
        elif attr.startswith('to_') and attr not in _ALLOWED_TO_NAMES:
            self.violations.append(f"不允许的导出类属性访问: .{attr}")
        self.generic_visit(node)


class _ModuleMemberVisitor(ast.NodeVisitor):
    """静态层限制 `pd.xxx` / `np.xxx` 的成员必须在白名单内。

    与运行时 _SafeModuleProxy 构成双保险：即便运行时代理被替换或绕过，
    静态校验阶段也会先拒绝未登记成员（如 pd.io / pd.core / np.lib /
    np.ctypeslib / pd.options / np.DataSource 这些库内部或网络入口）。
    """

    def __init__(self):
        self.violations: List[str] = []

    def visit_Attribute(self, node):
        value = node.value
        # 私有属性已由 _PrivateAttributeVisitor 报告，此处不重复
        if isinstance(value, ast.Name) and not node.attr.startswith('_'):
            if value.id == 'pd' and node.attr not in get_pd_allowed_members():
                self.violations.append(f"pd 模块不允许访问的成员: .{node.attr}")
            elif value.id == 'np' and node.attr not in get_np_allowed_members():
                self.violations.append(f"np 模块不允许访问的成员: .{node.attr}")
        self.generic_visit(node)


# ── AST 白名单 ────────────────────────────────────────────────
# 仅允许这些 AST 节点类型出现在转换代码中
# 不在白名单中的节点类型将被拒绝执行
AST_WHITELIST: Set[type] = {
    # 模块与表达式
    ast.Module, ast.Expr, ast.Assign, ast.AugAssign,
    # 变量与常量
    ast.Name, ast.Constant, ast.Num, ast.Str,
    # 运算符
    ast.UnaryOp, ast.BinOp, ast.BoolOp, ast.Compare,
    ast.UAdd, ast.USub, ast.Not, ast.Invert,
    ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod, ast.Pow,
    # 位运算符：pandas 布尔向量运算（& / | / ^）必需，无系统调用风险
    ast.BitAnd, ast.BitOr, ast.BitXor,
    ast.And, ast.Or,
    ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE, ast.Is, ast.IsNot, ast.In, ast.NotIn,
    # 数据结构
    ast.List, ast.Tuple, ast.Dict, ast.Set,
    # 索引与切片
    ast.Subscript, ast.Index, ast.Slice,
    # 属性访问与方法调用
    ast.Attribute, ast.Call, ast.keyword,
    # 控制流（有限允许）
    ast.If, ast.IfExp,
    # 循环（有限允许）
    ast.For, ast.While,
    # 推导式
    ast.ListComp, ast.DictComp, ast.SetComp, ast.GeneratorExp,
    ast.comprehension,
    # 函数定义（允许 lambda 和 def）
    ast.Lambda, ast.FunctionDef, ast.Return,
    ast.arguments, ast.arg,
    # 类型相关
    ast.Starred,
}

# Python 3.12+ 移除了 ast.Num/ast.Str，用 ast.Constant 替代
# 但为了兼容性，如果存在则保留
for _t in (getattr(ast, 'Num', None), getattr(ast, 'Str', None),
           getattr(ast, 'Index', None), getattr(ast, 'NameConstant', None)):
    if _t is not None:
        AST_WHITELIST.add(_t)


class CodeValidationError(TransformError):
    """代码安全校验失败时抛出的错误。"""
    pass


def _strip_comments_and_strings(code: str) -> str:
    """剥离代码中的注释和字符串字面量，返回纯代码文本。

    防止黑名单子串匹配误报注释中的关键字（如 `# import pandas`）。
    保留字符串内容用于检测，因为某些攻击可能通过字符串拼接构造危险调用。
    """
    # 剥离 # 注释（不跨行）
    lines = []
    in_string = False
    string_char = None
    for line in code.split('\n'):
        result_chars = []
        i = 0
        while i < len(line):
            c = line[i]
            if in_string:
                result_chars.append(c)
                if c == string_char and (i == 0 or line[i-1] != '\\'):
                    in_string = False
                    string_char = None
            elif c in ('"', "'"):
                in_string = True
                string_char = c
                result_chars.append(c)
            elif c == '#':
                # 注释开始，跳过本行剩余部分
                break
            else:
                result_chars.append(c)
            i += 1
        lines.append(''.join(result_chars))
    return '\n'.join(lines)


def validate_code_blacklist(code: str) -> List[str]:
    """关键字黑名单校验。返回匹配到的危险关键字列表（空列表表示通过）。

    在匹配前剥离注释，防止注释中的关键字（如 `# import pandas`）导致误报。
    字符串字面量保留检测，因为某些绕过手法通过字符串拼接构造调用名。
    """
    violations = []
    # 剥离注释后进行匹配
    code_clean = _strip_comments_and_strings(code)
    code_lower = code_clean.lower()
    for keyword in KEYWORD_BLACKLIST:
        kw_lower = keyword.lower()
        if kw_lower in code_lower:
            violations.append(keyword)
    return violations


def validate_code_ast(code: str) -> List[str]:
    """AST 白名单校验。解析代码的抽象语法树，返回不在白名单中的节点类型列表。

    同时做危险属性名检测（DANGEROUS_ATTRIBUTES），拦截 pd.read_csv / np.load 等
    模块级文件 I/O 绕过手法。
    """
    violations = []
    try:
        tree = ast.parse(code)
    except SyntaxError as e:
        return [f"语法错误: {e}"]

    for node in ast.walk(tree):
        # ast.Load / ast.Store / ast.Del 是 Name 节点的上下文，不算违规
        if isinstance(node, (ast.Load, ast.Store, ast.Del)):
            continue
        if type(node) not in AST_WHITELIST:
            violations.append(f"不允许的语法节点: {type(node).__name__}")

    # 危险属性名检测（独立于白名单，精确匹配属性访问，不误伤字符串字面量）
    visitor = _DangerousAttributeVisitor()
    visitor.visit(tree)
    violations.extend(visitor.violations)

    # 私有属性 / 导出类属性 / 明文 I/O 拦截（允许名单思路，fail-closed）
    private_visitor = _PrivateAttributeVisitor()
    private_visitor.visit(tree)
    violations.extend(private_visitor.violations)

    # pd / np 成员访问的静态白名单校验（与运行时代理双保险）
    module_visitor = _ModuleMemberVisitor()
    module_visitor.visit(tree)
    violations.extend(module_visitor.violations)

    # 去重并保持顺序：同一属性可能同时命中多条规则，避免重复报告
    seen = set()
    unique_violations: List[str] = []
    for item in violations:
        if item not in seen:
            seen.add(item)
            unique_violations.append(item)

    return unique_violations


class DataTransformer:
    """执行 LLM 生成的数据转换代码。

    安全执行流程（三层校验，无需用户确认）：
    1. 黑名单校验 → 拒绝包含危险关键字的代码
    2. AST 白名单校验 → 拒绝包含不允许语法节点的代码
    3. 沙箱执行 → 仅暴露安全的内置函数，带超时和资源限制
    """

    # 沙箱执行的时间限制（秒）
    SANDBOX_TIMEOUT_SECONDS = 10
    # 沙箱执行的最大递归深度
    SANDBOX_MAX_RECURSION = 500

    def __init__(self, timeout: int = None):
        """
        Args:
            timeout: 沙箱执行超时时间（秒），默认 SANDBOX_TIMEOUT_SECONDS。
        """
        self.timeout = timeout or self.SANDBOX_TIMEOUT_SECONDS

    def transform(self, df: pd.DataFrame, code: str) -> pd.DataFrame:
        """
        执行转换代码。

        code 中可使用: df, pd, np
        code 必须产出: result (pd.DataFrame)

        执行前会依次进行：
        1. 关键字黑名单校验
        2. AST 白名单校验
        3. 沙箱执行（无需用户确认，三层校验已保证安全）
        """
        if not code or not code.strip():
            return df

        # ── 第1步：关键字黑名单校验 ──
        blacklist_violations = validate_code_blacklist(code)
        if blacklist_violations:
            raise CodeValidationError(
                f"代码包含危险关键字，已阻止执行: {', '.join(blacklist_violations)}",
                ErrorCode.TRANSFORM_EXEC_ERROR,
                details={
                    'code': code,
                    'violations': blacklist_violations,
                    'reason': '这些关键字可能用于文件操作、网络访问、动态执行或系统命令，'
                              '在数据转换场景中不需要。如确需使用，请检查数据是否需要预处理。',
                    'suggestion': '移除这些危险关键字；如确需文件/网络操作，请改用其他工具预处理数据后再导入',
                },
            )

        # ── 第2步：AST 白名单校验 ──
        ast_violations = validate_code_ast(code)
        if ast_violations:
            raise CodeValidationError(
                f"代码包含不允许的语法结构，已阻止执行: {', '.join(ast_violations)}",
                ErrorCode.TRANSFORM_EXEC_ERROR,
                details={
                    'code': code,
                    'violations': ast_violations,
                    'reason': '数据转换代码仅允许使用赋值、运算、方法调用、条件判断、'
                              '循环和推导式等基本语法。不允许导入模块、定义类、'
                              '异常处理等复杂结构。',
                    'suggestion': '仅使用赋值、运算、方法调用、条件判断、循环和推导式等基本语法；去掉 import、类定义、异常处理等结构',
                },
            )

        # ── 第3步：沙箱执行 ──
        return self._execute_in_sandbox(df, code)

    def _execute_in_sandbox(self, df: pd.DataFrame, code: str) -> pd.DataFrame:
        """在受限沙箱中执行代码。

        安全措施：
        - pd / np 以受限代理注入，仅白名单成员可达（与 AST 校验互补的纵深防御）
        - 仅暴露安全的内置函数
        - 设置递归深度上限，防止栈溢出
        - 跨平台执行超时：Unix 用 signal.SIGALRM；Windows 等无 SIGALRM 平台
          用守护线程 + join(timeout)
        """
        local_vars = {
            'df': df.copy(),
            'pd': _SafeModuleProxy(pd, get_pd_allowed_members(), 'pd'),
            'np': _SafeModuleProxy(np, get_np_allowed_members(), 'np'),
        }
        # 安全沙箱：仅暴露安全的内置函数，禁止 open/exec/eval/__import__ 等
        safe_builtins = {
            'len': len, 'range': range, 'list': list, 'dict': dict,
            'str': str, 'int': int, 'float': float, 'bool': bool,
            'sorted': sorted, 'enumerate': enumerate, 'zip': zip,
            'map': map, 'filter': filter, 'sum': sum, 'min': min, 'max': max,
            'abs': abs, 'round': round, 'set': set, 'tuple': tuple,
            'isinstance': isinstance, 'hasattr': hasattr, 'print': print,
            'True': True, 'False': False, 'None': None,
        }
        global_vars = {'__builtins__': safe_builtins}

        # 限制递归深度，防止递归攻击导致栈溢出
        original_recursion_limit = sys.getrecursionlimit()
        sys.setrecursionlimit(self.SANDBOX_MAX_RECURSION)

        try:
            self._exec_with_timeout(code, global_vars, local_vars)
        except TimeoutError:
            raise TransformError(
                f"转换代码执行超时（超过 {self.timeout} 秒），可能存在无限循环",
                ErrorCode.TRANSFORM_EXEC_ERROR,
                details={'code': code, 'timeout': self.timeout,
                         'suggestion': '检查代码是否含死循环或过重计算；如需更复杂处理，请在本地用 pandas 完成后再导入'},
            )
        except CodeValidationError:
            # 代理层白名单拒绝：保留原始结构化错误（含 violations / suggestion），
            # 不再二次包装，避免丢失定位信息
            raise
        except Exception as e:
            raise TransformError(
                f"转换代码执行失败: {e}",
                ErrorCode.TRANSFORM_EXEC_ERROR,
                details={'code': code, 'error': str(e),
                         'suggestion': '根据报错信息修正转换代码；可先用 print(df.columns) 或 print(df.head()) 检查列名与数据类型'},
            )
        finally:
            # 恢复递归深度
            sys.setrecursionlimit(original_recursion_limit)

        if 'result' not in local_vars:
            raise TransformError(
                "转换代码必须产出 result 变量",
                ErrorCode.TRANSFORM_NO_RESULT,
                details={'code': code},
            )

        result = local_vars['result']
        if not isinstance(result, pd.DataFrame):
            raise TransformError(
                f"result 必须是 DataFrame，实际类型: {type(result).__name__}",
                ErrorCode.TRANSFORM_INVALID_RESULT,
                details={'code': code, 'result_type': type(result).__name__},
            )

        if result.empty:
            raise TransformError(
                "转换后数据为空，请检查转换逻辑",
                ErrorCode.TRANSFORM_EMPTY_RESULT,
                details={'code': code},
            )

        return result

    # ── 执行与超时 ─────────────────────────────────────────────
    @staticmethod
    def _exec_raw(code: str, global_vars: dict, local_vars: dict) -> None:
        """在已构建的受限命名空间中执行 transform 代码。

        print 重定向到 stderr，避免污染 cli.py 末尾输出到 stdout 的 JSON 契约。
        """
        with contextlib.redirect_stdout(sys.stderr):
            exec(code, global_vars, local_vars)

    def _exec_with_timeout(self, code: str, global_vars: dict, local_vars: dict) -> None:
        """跨平台执行超时控制；超时抛 TimeoutError 由调用方包装为结构化错误。

        - Unix：signal.SIGALRM，可中断正在执行的任意代码（最强手段）；
        - 其他平台（Windows 无 SIGALRM）：守护线程 + join(timeout)。
          线程无法被强杀，但本技能运行于一次性 CLI 进程，超时抛错后进程立即
          退出，守护线程随之回收，不会残留。
        """
        if hasattr(signal, 'SIGALRM'):
            def _timeout_handler(signum, frame):
                raise TimeoutError("转换代码执行超时")

            armed = False
            old_handler = None
            try:
                old_handler = signal.signal(signal.SIGALRM, _timeout_handler)
                signal.alarm(self.timeout)
                armed = True
            except (ValueError, OSError, ImportError):
                # 非主线程等场景无法使用 signal，回退到线程方案
                armed = False

            if armed:
                try:
                    self._exec_raw(code, global_vars, local_vars)
                finally:
                    signal.alarm(0)
                    if old_handler is not None:
                        signal.signal(signal.SIGALRM, old_handler)
                return

        # ── 无 SIGALRM（Windows）或 signal 不可用：守护线程 + join 超时 ──
        errors: List[BaseException] = []

        def _target():
            try:
                self._exec_raw(code, global_vars, local_vars)
            except BaseException as exc:  # noqa: BLE001 - 需原样回传主线程
                errors.append(exc)

        worker = threading.Thread(
            target=_target, daemon=True, name='sc-transform-sandbox')
        worker.start()
        worker.join(self.timeout)

        if worker.is_alive():
            raise TimeoutError("转换代码执行超时")
        if errors:
            raise errors[0]
