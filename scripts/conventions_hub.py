"""The `hub-client-id` rule of the conventions ratchet: a hub call or hub client that sends no `X-Client-Id`.

Every fleet app that calls a local LLM hub names itself on every request with `X-Client-Id: <repo>/<feature>`
(the architecture decision "hub callers identify themselves"), so a hub's request and error rows say who
sent them. This reader finds the hub calls stdlib `ast` can see in one module and reports each one whose
call site sets no such header. `scripts/conventions_ratchet.py` loads it from beside itself only when a
repo enables the rule (manifest key `conventions_hub`). Nothing here reads a config, a baseline or git.
Stdlib only.
"""

from __future__ import annotations

import ast
import re


def _dotted(node: ast.expr) -> str:
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return ""
    parts.append(node.id)
    return ".".join(reversed(parts))


HUB_CLIENT_ID_RULE = "hub-client-id"
#: The SDK clients the fleet points at a hub; given a `base_url=`, one is a hub client by convention.
_HUB_SDK_CLIENTS = frozenset({"anthropic.Anthropic", "anthropic.AsyncAnthropic", "openai.OpenAI", "openai.AsyncOpenAI"})
_HUB_HTTP_CLIENTS = frozenset({"httpx.Client", "httpx.AsyncClient"})
_HUB_MODULES = frozenset({"anthropic", "openai", "httpx", "urllib", "urllib.request", "urllib.parse", "os"})
#: A request method whose url is the first argument, or the second after the HTTP method.
_HUB_VERBS = frozenset({"get", "post", "put", "patch", "delete", "head"})
_HUB_METHOD_VERBS = frozenset({"request", "stream"})
#: String methods that keep a url a url, and the calls that build one from their arguments.
_URL_KEEPS = frozenset({"rstrip", "strip", "lstrip", "removesuffix", "removeprefix", "format", "replace"})
_URL_BUILDERS = frozenset({"str", "urllib.parse.urljoin", "os.getenv", "os.environ.get"})
#: The loopback hub ports (local-llm-hub 8000, local-llm-hub-lite 8020), and the hub API paths.
_HUB_PORT = re.compile(r"(?:127\.0\.0\.1|localhost|\[::1\]):80[02]0(?!\d)", re.IGNORECASE)
_HUB_PATH = re.compile(r"/v1/(?:messages|chat/completions|completions|audio/|models(?![\w-])|embeddings)")
_IDENTIFIER = re.compile(r"[A-Za-z_][\w.]*\Z")
_CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")
_HUB_FIX = "send `X-Client-Id: <repo>/<feature>` on every hub request (ADR: hub callers identify themselves)"


def _hub_named(name: str) -> bool:
    """`HUB_URL`, `config.hub.base_url`, `llmHubUrl`: an identifier with a `hub` word (never `github`)."""
    return "hub" in re.split(r"[^a-z0-9]+", _CAMEL.sub("_", name).lower())


def _carries_id(value: ast.expr) -> bool:
    """Can this headers value carry X-Client-Id? Only a literal dict without the key (or a spread) cannot."""
    if not isinstance(value, ast.Dict):
        return True  # a value the code cannot see: missed, never invented
    return any(key is None or not isinstance(key, ast.Constant) or str(key.value).lower() == "x-client-id"
               for key in value.keys)


class _HubCalls(ast.NodeVisitor):
    """Hub requests and hub clients built with no `X-Client-Id` header."""

    def __init__(self, tree: ast.Module) -> None:
        self.aliases: dict[str, str] = {}
        # (scope, name) -> values assigned there; `self.x` and module names live in the module scope.
        self.assigns: dict[tuple[int, str], list[ast.expr]] = {}
        self.decorators: set[int] = set()  # a route decorator (`@app.post("/v1/messages")`) serves, never calls
        self.scopes: list[ast.AST] = [tree]
        self.hits: list[tuple[ast.AST, str, str]] = []
        self._collect(tree, tree)

    def _collect(self, node: ast.AST, scope: ast.AST) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.Assign, ast.AnnAssign)) and child.value is not None:
                for target in child.targets if isinstance(child, ast.Assign) else [child.target]:
                    name = _dotted(target) if isinstance(target, (ast.Name, ast.Attribute)) else ""
                    if name:
                        home = scope if isinstance(target, ast.Name) else self.scopes[0]
                        self.assigns.setdefault((id(home), name), []).append(child.value)
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                self.decorators |= {id(d) for d in child.decorator_list}
            self._collect(child, child if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)) else scope)

    def _values(self, name: str) -> list[ast.expr]:
        """What a name was assigned: in the innermost function that assigns it, else at module level."""
        for scope in reversed(self.scopes):
            found = self.assigns.get((id(scope), name))
            if found:
                return found
        return []

    def _resolve(self, node: ast.expr) -> str:
        head, _, rest = _dotted(node).partition(".")
        target = self.aliases.get(head)
        if target is None:
            return ""
        return f"{target}.{rest}" if rest else target

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            if alias.name in _HUB_MODULES:
                self.aliases[alias.asname or alias.name.split(".")[0]] = alias.name if alias.asname else \
                    alias.name.split(".")[0]

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        if node.module in _HUB_MODULES and not node.level:
            for alias in node.names:
                self.aliases[alias.asname or alias.name] = f"{node.module}.{alias.name}"

    def _evidence(self, node: ast.expr | None, depth: int = 0) -> set[str]:
        """Why an expression builds a hub url: `port` (a loopback hub port), `path` (a hub API path), `name`."""
        if node is None or depth > 6:
            return set()
        if isinstance(node, ast.Constant):
            text = node.value if isinstance(node.value, str) else ""
            return {*(["port"] if _HUB_PORT.search(text) else []), *(["path"] if _HUB_PATH.search(text) else [])}
        parts: list[ast.expr] = []
        found: set[str] = set()
        if isinstance(node, ast.JoinedStr):
            parts = [v.value if isinstance(v, ast.FormattedValue) else v for v in node.values]
        elif isinstance(node, ast.BinOp):
            parts = [node.left, node.right]
        elif isinstance(node, (ast.Name, ast.Attribute)):
            name = _dotted(node)
            found |= {"name"} if name and _hub_named(name) else set()
            parts = self._values(name) if name else []
        elif isinstance(node, ast.Subscript):  # `cfg["hub_url"]`, `config["hub"]["url"]`
            key = node.slice
            found |= {"name"} if isinstance(key, ast.Constant) and _hub_named(str(key.value)) else set()
            parts = [node.value]
        elif isinstance(node, ast.Call):
            func = node.func
            callee = _dotted(func)
            if callee and _hub_named(callee):  # `hub_url.base_url(cfg)`, `self.hub.base_url()`
                found.add("name")
            if isinstance(func, ast.Attribute) and func.attr in _URL_KEEPS:
                parts = [func.value]
            elif self._resolve(func) in _URL_BUILDERS or callee in ("str", "urljoin"):
                parts = list(node.args)
                found |= {"name"} if any(isinstance(a, ast.Constant) and isinstance(a.value, str)
                                         and _IDENTIFIER.match(a.value) and _hub_named(a.value)
                                         for a in node.args) else set()
        for part in parts:
            found |= self._evidence(part, depth + 1)
        return found

    def _relative(self, node: ast.expr) -> bool:
        """A bare path (`"/v1/messages"`, or a name bound only to one): the client's own base_url holds the hub."""
        values = [node] if isinstance(node, ast.Constant) else self._values(node.id) if isinstance(node, ast.Name) \
            else []
        return bool(values) and all(isinstance(v, ast.Constant) and str(v.value).startswith("/") for v in values)

    def _is_request(self, node: ast.expr) -> bool:
        """`Request(...)`, or a name only ever bound to one: `urlopen` of it is judged at the `Request`."""
        values = [node] if isinstance(node, ast.Call) else self._values(node.id) if isinstance(node, ast.Name) else []
        return any(isinstance(v, ast.Call) and self._resolve(v.func) == "urllib.request.Request" for v in values)

    @staticmethod
    def _carries(node: ast.Call, keyword: str, position: int | None = None) -> bool:
        if any(kw.arg is None for kw in node.keywords):
            return True  # `**kw` may carry it
        value = next((kw.value for kw in node.keywords if kw.arg == keyword), None)
        if value is None and position is not None and len(node.args) > position:
            value = node.args[position]
        return value is not None and _carries_id(value)

    @staticmethod
    def _url(node: ast.Call, position: int) -> ast.expr | None:
        url = next((kw.value for kw in node.keywords if kw.arg == "url"), None)
        return url if url is not None else node.args[position] if len(node.args) > position else None

    def _hit(self, node: ast.AST, what: str) -> None:
        self.hits.append((node, HUB_CLIENT_ID_RULE, f"{what} sends no X-Client-Id; {_HUB_FIX}"))

    def visit_FunctionDef(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        self.scopes.append(node)
        self.generic_visit(node)
        self.scopes.pop()

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_Call(self, node: ast.Call) -> None:
        name = self._resolve(node.func)
        func = node.func
        base = next((kw.value for kw in node.keywords if kw.arg == "base_url"), None)
        if name in _HUB_SDK_CLIENTS and base is not None and not self._carries(node, "default_headers"):
            self._hit(node, f"`{name.split('.')[-1]}(base_url=...)` hub client")
        elif name in _HUB_HTTP_CLIENTS and self._evidence(base) and not self._carries(node, "headers"):
            self._hit(node, f"`{name}(base_url=<hub>)`")
        elif name == "urllib.request.Request":
            if self._evidence(self._url(node, 0)) - {"port"} and not self._carries(node, "headers", 2):
                self._hit(node, "`Request(<hub url>)`")
        elif name == "urllib.request.urlopen":
            url = self._url(node, 0)
            if url is not None and not self._is_request(url) and self._evidence(url) - {"port"}:
                self._hit(node, "`urlopen(<hub url>)`")
        elif (isinstance(func, ast.Attribute) and id(node) not in self.decorators
              and func.attr in _HUB_VERBS | _HUB_METHOD_VERBS):
            url = self._url(node, 1 if func.attr in _HUB_METHOD_VERBS else 0)
            # A port alone is any app's default (`localhost:8000`); a request needs a hub path or a hub name.
            if (url is not None and self._evidence(url) - {"port"} and not self._relative(url)
                    and not self._carries(node, "headers")):
                self._hit(node, f"`.{func.attr}(<hub url>)`")
        self.generic_visit(node)


def hub_client_id_hits(tree: ast.Module, rules: frozenset[str]) -> list[tuple[ast.AST, str, str]]:
    """`(node, rule, message)` for every hub call or hub client with no `X-Client-Id`, when the rule is on.

    A hub call is an Anthropic or OpenAI SDK client given a `base_url=` (the fleet routes those through a
    hub), an `httpx` client whose `base_url` is a hub, or a request or `urllib` call whose url carries a hub
    API path (`/v1/messages`, `/v1/models`, ...) or a value named `hub`. A headers value the code cannot
    see (a variable, a `**` spread) counts as carrying it: missed, never invented.
    """
    if HUB_CLIENT_ID_RULE not in rules:
        return []
    walker = _HubCalls(tree)
    walker.visit(tree)
    return walker.hits
