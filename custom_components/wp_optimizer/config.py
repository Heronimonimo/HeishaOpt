"""The settings a user can change (settings.yaml) and the tuning values (tuning.yaml), read as one: CFG.

Read once, at import. Home Assistant imports an integration's modules in an executor during
setup, so this small synchronous file read does not run in the event loop.

With PyYAML (always there in Home Assistant) the file is read with `yaml.safe_load`; without it
(tests, tools) a small parser for a strict subset of YAML is used. The subset, and both files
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

_HERE = os.path.dirname(os.path.abspath(__file__))
PATHS = tuple(os.path.join(_HERE, name) for name in ("settings.yaml", "tuning.yaml"))

_KEY = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")
_BAD_KEYS = {"y", "n", "yes", "no", "on", "off", "true", "false", "null"}
_INT = re.compile(r"-?(0|[1-9][0-9]*)\Z")
_FLOAT = re.compile(r"-?(0|[1-9][0-9]*)\.[0-9]+([eE][-+][0-9]+)?\Z")


class ConfigError(ValueError):
    """A YAML file is outside the supported subset (or not valid)."""


def _err(n: int, msg: str) -> ConfigError:
    return ConfigError(f"line {n}: {msg}")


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


def _dump_scalar(v) -> str:
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        if v != v or v in (float("inf"), float("-inf")):
            raise ValueError("no NaN or infinity in the YAML subset")
        r = repr(v)
        # 1e-05 → 1.0e-05 (the subset needs digits.digits and a signed exponent)
        if "e" in r or "E" in r:
            m, e = r.lower().split("e")
            if "." not in m:
                m += ".0"
            r = m + "e" + (e if e[0] in "+-" else "+" + e)
        elif "." not in r:
            r += ".0"
        return r
    if isinstance(v, str):
        return '"' + v.replace("\\", "\\\\").replace('"', '\\"') + '"'
    if isinstance(v, (list, tuple)) and all(not isinstance(x, (dict, list, tuple)) for x in v):
        return "[" + ", ".join(_dump_scalar(x) for x in v) + "]"
    if isinstance(v, (list, tuple)) and v and all(isinstance(x, (list, tuple)) and
                                                  all(not isinstance(y, (dict, list, tuple)) for y in x) for x in v):
        return "[" + ", ".join(_dump_scalar(x) for x in v) + "]"     # a list of flat lists (e.g. [[-20, -26], [5, -6]])
    raise ValueError(f"not a scalar, a flat list or a list of flat lists: {v!r}")


def dump(obj, indent: int = 0) -> str:
    """YAML text inside the strict subset (parse(dump(x)) == x): mappings with identifier keys, flat lists inline,
    lists of mappings as blocks, numbers, true / false / null and double-quoted strings."""
    pad = " " * indent
    out = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if not _KEY.match(str(k)) or str(k).lower() in _BAD_KEYS:
                raise ValueError(f"unsupported key {k!r}")
            if isinstance(v, dict) and v:
                out.append(f"{pad}{k}:\n" + dump(v, indent + 2))
            elif isinstance(v, (list, tuple)) and any(isinstance(x, dict) for x in v):
                out.append(f"{pad}{k}:\n" + dump(list(v), indent + 2))
            elif isinstance(v, dict):
                raise ValueError(f"empty mapping for {k!r} (use null)")
            else:
                out.append(f"{pad}{k}: {_dump_scalar(v)}\n")
        return "".join(out)
    if isinstance(obj, (list, tuple)):
        for item in obj:
            if isinstance(item, dict):
                body = dump(item, indent + 2)
                out.append(pad + "- " + body[indent + 2:])
            else:
                out.append(f"{pad}- {_dump_scalar(item)}\n")
        return "".join(out)
    return pad + _dump_scalar(obj) + "\n"


def load(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        text = f.read()
    try:
        import yaml
    except ImportError:
        try:
            return parse(text)
        except ConfigError as e:
            raise ConfigError(f"{os.path.basename(path)} {e}") from e
    return yaml.safe_load(text)


def _load_all() -> dict:
    """Both files in one; a section stands in one of them only."""
    out: dict = {}
    for path in PATHS:
        part = load(path)
        twice = out.keys() & part.keys()
        if twice:
            raise ConfigError(f"{os.path.basename(path)}: section in both files: {sorted(twice)}")
        out.update(part)
    return out


CFG: dict = _load_all()


def setting_default(key: str):
    """Default of a setting entity (number or switch) as defined in settings.yaml, or the value of an internal setting
    (internal_settings: former settings, fixed since step 7): for code defaults that the coordinator always fills from
    that setting (one source for the value)."""
    if key in CFG.get("internal_settings", {}):
        return CFG["internal_settings"][key]
    for sec in ("settings_numbers", "settings_switches"):
        if key in CFG[sec]:
            return CFG[sec][key]["default"]
    raise KeyError(key)
