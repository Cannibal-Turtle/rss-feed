# host_utils/__init__.py
"""Discover host adapters without importing unused host modules.

Each adapter declares a literal HOST_ADAPTER = (host name, utility export).
The host name matches the name in its host TOML; the export is its existing
utility dictionary. Both top-level modules and packages are supported.
"""

import ast
from functools import lru_cache
from importlib import import_module
from pathlib import Path
from typing import Any

# Compatibility: keep a default UA/headers for callers that import these.
UA_STR = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"
DEFAULT_HEADERS = {"User-Agent": UA_STR}

_CACHE: dict[str, Any] = {}


@lru_cache(maxsize=1)
def _discover_adapters():
    """Read explicit adapter declarations once, without executing host code."""
    root = Path(__file__).resolve().parent
    loaders = {}
    exports = {}
    for entry in sorted(root.iterdir()):
        if entry.name.startswith("_"):
            continue
        if entry.is_file() and entry.suffix == ".py":
            source, module = entry, entry.stem
        elif entry.is_dir() and (entry / "__init__.py").is_file():
            source, module = entry / "__init__.py", entry.name
        else:
            continue
        if not module.isidentifier():
            continue

        text = source.read_text(encoding="utf-8-sig")
        if "HOST_ADAPTER" not in text:
            continue  # ordinary helpers are not adapters
        declarations = [
            node.value for node in ast.parse(text, filename=str(source)).body
            if isinstance(node, ast.Assign)
            and any(isinstance(target, ast.Name) and target.id == "HOST_ADAPTER"
                    for target in node.targets)
        ]
        if not declarations:
            continue
        try:
            if len(declarations) != 1:
                raise ValueError("expected exactly one declaration")
            declaration = ast.literal_eval(declarations[0])
            if not isinstance(declaration, tuple) or len(declaration) != 2:
                raise ValueError("expected (host name, utility export)")
            name, export = declaration
            if (not isinstance(name, str) or not name.strip()
                    or not isinstance(export, str) or not export.isidentifier()
                    or export.startswith("_")):
                raise ValueError("invalid host name or utility export")
        except (ValueError, TypeError, SyntaxError) as exc:
            raise ValueError(f"Invalid HOST_ADAPTER in {source}: {exc}") from exc

        name = name.strip()
        key = name.casefold()
        if key in loaders:
            raise ValueError(f"Duplicate host adapter for {name!r}: {source}")
        loaders[key] = (name, f".{module}", export)

        # Keep old root-level named utility imports working. New adapters may
        # all use HOST_UTILS, which is intentionally local to their module.
        if export != "HOST_UTILS" and export.endswith("_UTILS"):
            if export in exports or export in globals():
                raise ValueError(f"Duplicate or reserved adapter export {export!r}: {source}")
            exports[export] = name
    return loaders, exports


def get_host_utils(host: str):
    """Return the utility dictionary for one host, importing only that host."""
    raw = (host or "").strip()
    key = raw.casefold()
    loaders, _ = _discover_adapters()
    if key not in loaders:
        known = ", ".join(sorted(item[0] for item in loaders.values()))
        raise KeyError(f"Unknown or unimplemented host: {raw!r}. Known hosts: {known}")

    if key not in _CACHE:
        name, module_path, attr_name = loaders[key]
        module = import_module(module_path, __name__)
        utils = getattr(module, attr_name, None)
        if not isinstance(utils, dict):
            raise TypeError(f"Host adapter {name!r} must export a dictionary named {attr_name}")
        _CACHE[key] = utils
    return _CACHE[key]


def __getattr__(name: str):
    """Keep legacy named imports lazy without listing hosts in this registry."""
    if name != "__all__" and (name.startswith("_") or not name.endswith("_UTILS")):
        raise AttributeError(name)
    _, exports = _discover_adapters()
    if name == "__all__":
        return ["get_host_utils", "UA_STR", "DEFAULT_HEADERS", *sorted(exports)]
    if name in exports:
        return get_host_utils(exports[name])
    raise AttributeError(name)
