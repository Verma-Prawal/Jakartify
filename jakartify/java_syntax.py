"""Thin wrapper around tree-sitter-java.

tree-sitter is used (instead of a Java-8-only parser) because migrated code may use
Java 17-21 syntax such as records, `var`, switch expressions and text blocks.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

import tree_sitter_java as tsj
from tree_sitter import Language, Node, Parser

_TYPE_DECLS = {
    "class_declaration",
    "interface_declaration",
    "enum_declaration",
    "record_declaration",
    "annotation_type_declaration",
}


@lru_cache(maxsize=1)
def _parser() -> Parser:
    return Parser(Language(tsj.language()))


@dataclass
class JavaOutline:
    ok: bool
    package: str
    imports: list[str]
    types: list[str]
    type_refs: set[str]
    error_lines: list[int]


def _text(node: Node, src: bytes) -> str:
    return src[node.start_byte : node.end_byte].decode("utf-8", errors="replace")


def _collect_errors(node: Node, out: list[int], limit: int = 20) -> None:
    if len(out) >= limit:
        return
    if node.type == "ERROR" or node.is_missing:
        out.append(node.start_point[0] + 1)
    for child in node.children:
        if child.has_error or child.type == "ERROR" or child.is_missing:
            _collect_errors(child, out, limit)


def outline(code: str) -> JavaOutline:
    src = code.encode("utf-8")
    tree = _parser().parse(src)
    root = tree.root_node
    package = ""
    imports: list[str] = []
    types: list[str] = []
    refs: set[str] = set()

    for child in root.children:
        if child.type == "package_declaration":
            for c in child.children:
                if c.type in ("scoped_identifier", "identifier"):
                    package = _text(c, src)
        elif child.type == "import_declaration":
            imports.append(_text(child, src).removeprefix("import").strip().rstrip(";").strip())
        elif child.type in _TYPE_DECLS:
            name = child.child_by_field_name("name")
            if name is not None:
                types.append(_text(name, src))

    stack = [root]
    while stack:
        node = stack.pop()
        if node.type in ("type_identifier", "identifier") and node.parent is not None:
            t = _text(node, src)
            if t[:1].isupper():
                refs.add(t)
        stack.extend(node.children)

    errors: list[int] = []
    if root.has_error:
        _collect_errors(root, errors)
    return JavaOutline(
        ok=not root.has_error,
        package=package,
        imports=imports,
        types=types,
        type_refs=refs,
        error_lines=errors,
    )


def is_valid_java(code: str) -> bool:
    return not _parser().parse(code.encode("utf-8")).root_node.has_error
