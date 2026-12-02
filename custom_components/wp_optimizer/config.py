"""The tunable values and the setting definitions, from settings.yaml (next to this file).

Read once, at import. Home Assistant imports an integration's modules in an executor during
setup, so this small synchronous file read does not run in the event loop.

With PyYAML (always there in Home Assistant) the file is read with `yaml.safe_load`; without it
(tests, tools) a small parser for a strict subset of YAML is used. The subset, and settings.yaml
has to stay inside it, so that both give the same result:
  * nested mappings by 2-space indentation; keys are plain identifiers ([A-Za-z_][A-Za-z0-9_]*,
    not yes/no/on/off/y/n/true/false/null: YAML 1.1 reads those as booleans), no duplicates
  * block lists `- value` and `- key: value` (a list of mappings), indented under their key
  * inline lists `[a, b, [c, d]]` on one line
  * scalars: int (no leading zero, no sign but a minus), float (digits, a dot, digits; an exponent
    needs a sign: 1.0e-9), true / false / null, and double-quoted strings (escapes: \\" and \\\\ only)
  * comments: a whole line, or after a space
Anything else is rejected with its line number: unquoted strings, yes/no/on/off, `1e-9`, `.5`,
`010`, tabs, anchors and aliases, tags, flow mappings, single quotes and multi-line strings.
"""
from __future__ import annotations

import os
import re

PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "settings.yaml")

_KEY = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")
_BAD_KEYS = {"y", "n", "yes", "no", "on", "off", "true", "false", "null"}
_INT = re.compile(r"-?(0|[1-9][0-9]*)\Z")
_FLOAT = re.compile(r"-?(0|[1-9][0-9]*)\.[0-9]+([eE][-+][0-9]+)?\Z")


class ConfigError(ValueError):
    """settings.yaml is outside the supported subset (or not valid)."""


def _err(n: int, msg: str) -> ConfigError:
    return ConfigError(f"settings.yaml line {n}: {msg}")


def _strip_comment(text: str, n: int) -> str:
    """The line without its comment (a # at the start or after a space, outside a string)."""
    quoted, esc = False, False
    for i, ch in enumerate(text):
        if quoted:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                quoted = False
        elif ch == '"':
            quoted = True
        elif ch == "#":
            if i == 0 or text[i - 1] == " ":
                return text[:i].rstrip()
            raise _err(n, "'#' must follow a space to start a comment")
    if quoted:
        raise _err(n, "unterminated string (multi-line strings are not supported)")
    return text.rstrip()


def _string(s: str, n: int) -> str:
    body, out, i = s[1:-1], [], 0
    while i < len(body):
        ch = body[i]
        if ch == "\\":
            nxt = body[i + 1] if i + 1 < len(body) else ""
            if nxt not in ('"', "\\"):
                raise _err(n, f"unsupported escape \\{nxt} in a string")
            out.append(nxt)
            i += 2
            continue
        if ch == '"':
            raise _err(n, "unescaped quote inside a string")
        out.append(ch)
        i += 1
    return "".join(out)


def _split_list(s: str, n: int) -> list[str]:
    """Top-level items of an inline list body (commas outside strings and brackets)."""
    items, depth, quoted, esc, cur = [], 0, False, False, []
    for ch in s:
        if quoted:
            cur.append(ch)
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                quoted = False
            continue
        if ch == '"':
            quoted = True
        elif ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
            if depth < 0:
                raise _err(n, "unbalanced ']'")
        elif ch == "," and depth == 0:
            items.append("".join(cur).strip())
            cur = []
            continue
        cur.append(ch)
    if depth or quoted:
        raise _err(n, "unbalanced inline list")
    last = "".join(cur).strip()
    if items or last:
        items.append(last)
    if any(not it for it in items):
        raise _err(n, "empty item in an inline list")
    return items


def _scalar(s: str, n: int):
    if s.startswith("["):
        if not s.endswith("]"):
            raise _err(n, "an inline list must end the line with ']'")
        return [_scalar(it, n) for it in _split_list(s[1:-1], n)]
    if s.startswith('"'):
        if len(s) < 2 or not s.endswith('"'):
            raise _err(n, "a string must be one double-quoted value")
        return _string(s, n)
    if s == "true":
        return True
    if s == "false":
        return False
    if s == "null":
        return None
    if _INT.match(s):
        return int(s)
    if _FLOAT.match(s):
        return float(s)
    raise _err(n, f"unsupported value {s!r} (strings must be double-quoted; numbers like 1, -2, 0.5, 1.0e-9)")


def _key_value(text: str, n: int) -> tuple[str, str | None]:
    """'key: value' → (key, value); 'key:' → (key, None)."""
    if text.endswith(":"):
        key, rest = text[:-1], None
    else:
        if ": " not in text:
            raise _err(n, "expected 'key: value', 'key:' or '- item'")
        key, rest = text.split(": ", 1)
        rest = rest.strip()
        if not rest:
            raise _err(n, "empty value (write null)")
    if not _KEY.match(key) or key.lower() in _BAD_KEYS:
        raise _err(n, f"unsupported key {key!r} (a plain identifier, not yes/no/on/off/true/false/null)")
    return key, rest


def parse(text: str):
    """The strict-subset parser (see the module docstring)."""
    lines = []
    for n, raw in enumerate(text.splitlines(), 1):
        if "\t" in raw:
            raise _err(n, "tab character")
        body = _strip_comment(raw, n)
        if not body.strip():
            continue
        ind = len(body) - len(body.lstrip(" "))
        if ind % 2:
            raise _err(n, "indentation must be a multiple of 2 spaces")
        s = body.strip()
        if s[0] in "&*!|>{}'%?@`" or s in ("---", "..."):
            raise _err(n, f"unsupported YAML syntax {s[0]!r}")
        lines.append((n, ind, s))
    if not lines:
        return None
    pos = 0

    def block(ind: int):
        nonlocal pos
        n0, i0, s0 = lines[pos]
        if i0 != ind:
            raise _err(n0, "unexpected indentation")
        if s0 == "-" or s0.startswith("- "):
            out = []
            while pos < len(lines) and lines[pos][1] == ind:
                n, _, s = lines[pos]
                if not (s == "-" or s.startswith("- ")):
                    raise _err(n, "a mapping key among list items")
                item = s[2:].strip() if s != "-" else ""
                if not item:
                    raise _err(n, "an empty list item")
                if item[0] in "&*!|>{}'%?@`":
                    raise _err(n, f"unsupported YAML syntax {item[0]!r}")
                if item.startswith(("[", '"')) or ": " not in item and not item.endswith(":"):
                    out.append(_scalar(item, n))
                    pos += 1
                else:                                   # a mapping: its first key on the dash line
                    lines[pos] = (n, ind + 2, item)
                    out.append(block(ind + 2))
            return out
        out = {}
        while pos < len(lines) and lines[pos][1] == ind:
            n, _, s = lines[pos]
            if s == "-" or s.startswith("- "):
                raise _err(n, "a list item among mapping keys")
            key, rest = _key_value(s, n)
            if key in out:
                raise _err(n, f"duplicate key {key!r}")
            pos += 1
            if rest is not None:
                out[key] = _scalar(rest, n)
            elif pos < len(lines) and lines[pos][1] > ind:
                if lines[pos][1] != ind + 2:
                    raise _err(lines[pos][0], "indent a nested block by 2 spaces")
                out[key] = block(ind + 2)
            else:
                out[key] = None
        return out

    result = block(0)
    if pos < len(lines):
        raise _err(lines[pos][0], "unexpected indentation")
    return result


def load(path: str = PATH) -> dict:
    with open(path, encoding="utf-8") as f:
        text = f.read()
    try:
        import yaml
    except ImportError:
        return parse(text)
    return yaml.safe_load(text)


CFG: dict = load()


def setting_default(key: str):
    """Default of a setting entity (number or switch) as defined in settings.yaml: for code defaults
    that the coordinator always fills from that setting (one source for the value)."""
    for sec in ("settings_numbers", "settings_switches"):
        if key in CFG[sec]:
            return CFG[sec][key]["default"]
    raise KeyError(key)
