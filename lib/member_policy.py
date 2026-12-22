"""Member defaults and exclusions from the tool's shipped JSON only.

The index is explicit so losing a definition fails closed. Never discover
packs through the caller's configuration, compose extensions or run adapters.
"""
import json
import re
from functools import cache
from pathlib import Path
from typing import NamedTuple


class Policy(NamedTuple):
    default: dict
    homes: list
    home_env: list
    config_dirs: list
    canaries: dict


def _read(path):
    if path.resolve(strict=True) != path or not path.is_file():
        raise ValueError("expected an unlinked shipped definition")
    return json.loads(path.read_text(encoding="utf-8"))


def load():
    root = Path(__file__).resolve().parent / "providers"
    index = _read(root / "policy/member.json")
    names = index["providers"]
    default = None
    homes, env, config, canaries = [], [], [], {}
    if not isinstance(names, list) or len(set(names)) != len(names):
        raise ValueError("invalid shipped member provider list")
    for name in names:
        if not re.fullmatch("[a-z][a-z0-9-]{0,39}", name):
            raise ValueError("invalid shipped member provider name")
        doc = _read(root / (name + ".json"))
        if doc["kind"] != "provider" or doc["provider"] != name or doc["schema"] != 2:
            raise ValueError("unexpected shipped member definition")
        login = doc["resources"]["logins"]
        dirs = login.get("config_dirs", [])
        if not isinstance(dirs, list) or any(not re.fullmatch("[A-Za-z0-9][A-Za-z0-9._-]*", d) for d in dirs):
            raise ValueError("invalid shipped login directory")
        config.extend(dirs)
        if doc["surface"] == "cloud" and dirs:
            continue
        if doc["surface"] != "local":
            raise ValueError("invalid shipped member surface or missing login directories")
        if name == index["default_hook"] and doc["barrier"]["kind"] == "hook":
            default = doc
        paths, var = login["home_paths"], login["home_env"]
        key, path = login["canary"]["id"], login["canary"]["path"]
        entry = r"[.]?[A-Za-z0-9_][A-Za-z0-9._-]*"
        if (not isinstance(paths, list) or not all(re.fullmatch(entry, p) for p in paths)
                or not re.fullmatch("[A-Za-z_][A-Za-z0-9_]*", var)
                or not re.fullmatch("[a-z][a-z0-9-]{0,39}", key) or key in canaries
                or not re.fullmatch(entry + "/" + entry, path) or path.split("/")[0] not in paths
                or path in canaries.values()):
            raise ValueError("invalid shipped member home or canary")
        homes.extend(paths)
        env.append(var)
        canaries[key] = path
    if default is None:
        raise ValueError("missing default member hook")
    return Policy(default, homes, env, config, canaries)


# The escape scripts and their seeded targets must use the same snapshot.
shipped = cache(load)
