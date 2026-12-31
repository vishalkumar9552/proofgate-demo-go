"""Pure-stdlib content-addressed JSON test-impact cache for ProofGate Gate 2.

Caches per-file Python AST import sets and dynamic-import flags keyed by
`(rel_posix_path, sha256)` so repeated `oracle_scope: impacted` runs skip
redundant `ast.parse()` calls on unchanged test files.
"""

from __future__ import annotations

import ast
import hashlib
import json
import os
import secrets
import tempfile
from pathlib import Path

CACHE_SCHEMA_VERSION = 1


def _has_dynamic_import_calls(tree: ast.AST) -> bool:
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id == "__import__":
                return True
            if isinstance(node.func, ast.Attribute) and node.func.attr == "import_module":
                return True
    return False


def _extract_imports_and_dynamic(source: str, filename: str) -> tuple[list[str], bool]:
    try:
        tree = ast.parse(source, filename=filename)
    except SyntaxError:
        return [], False
    dynamic = _has_dynamic_import_calls(tree)
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported.add(alias.name)
                imported.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                imported.add(node.module)
                imported.add(node.module.split(".")[0])
                imported.add(node.module.split(".")[-1])
    return sorted(imported), dynamic


def default_cache_path(tree_root: Path) -> Path:
    """Return a per-repository cache file path inside the system temp directory."""
    # Anchor on repo folder name (stable across worktrees if caller passes repo_key, or worktree parent)
    key = hashlib.sha256(str(tree_root.resolve()).encode("utf-8")).hexdigest()[:16]
    return Path(tempfile.gettempdir()) / "proofgate-impact-cache" / f"impact-{key}.json"


def _load_cache(cache_path: Path) -> dict[str, dict[str, object]]:
    if not cache_path.is_file():
        return {}
    try:
        raw = json.loads(cache_path.read_text(encoding="utf-8", errors="replace"))
        if isinstance(raw, dict) and raw.get("schema") == CACHE_SCHEMA_VERSION and isinstance(raw.get("files"), dict):
            return dict(raw["files"])
    except (OSError, json.JSONDecodeError):
        pass
    return {}


def _save_cache_atomically(cache_path: Path, files_map: dict[str, dict[str, object]]) -> None:
    try:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = cache_path.parent / f".{cache_path.name}.{secrets.token_hex(4)}.tmp"
        payload = {"schema": CACHE_SCHEMA_VERSION, "files": files_map}
        tmp.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")
        os.replace(tmp, cache_path)
    except OSError:
        pass


def get_or_parse_test_imports(
    tree_root: Path,
    rel_files: list[str],
    cache_path: Path | None = None,
) -> tuple[dict[str, set[str]], bool, dict[str, int]]:
    """Return (imports_by_rel, any_dynamic_import, stats) using content-addressed SHA-256 caching."""
    cpath = cache_path or default_cache_path(tree_root)
    cached_files = _load_cache(cpath)
    imports_by_rel: dict[str, set[str]] = {}
    any_dynamic = False
    hits = 0
    misses = 0
    dirty = False

    for rel in rel_files:
        fpath = tree_root / rel
        try:
            raw_bytes = fpath.read_bytes()
        except OSError:
            continue
        digest = hashlib.sha256(raw_bytes).hexdigest()
        entry = cached_files.get(rel)
        if (
            isinstance(entry, dict)
            and entry.get("sha256") == digest
            and isinstance(entry.get("imports"), list)
            and isinstance(entry.get("dynamic"), bool)
        ):
            imports_by_rel[rel] = {str(x) for x in entry["imports"]}
            if entry["dynamic"]:
                any_dynamic = True
            hits += 1
        else:
            text = raw_bytes.decode("utf-8", errors="replace")
            imp_list, is_dyn = _extract_imports_and_dynamic(text, str(fpath))
            imports_by_rel[rel] = set(imp_list)
            if is_dyn:
                any_dynamic = True
            cached_files[rel] = {"sha256": digest, "imports": imp_list, "dynamic": is_dyn}
            misses += 1
            dirty = True

    if dirty:
        _save_cache_atomically(cpath, cached_files)

    return imports_by_rel, any_dynamic, {"hits": hits, "misses": misses}
