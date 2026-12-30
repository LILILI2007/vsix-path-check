"""Offline VS Code extension contribution path audit."""
import argparse
from collections import defaultdict
import json
import stat
import zipfile
import zlib

LIMIT = 4 * 1024 * 1024
PATH_GROUPS = ("grammars", "snippets", "themes", "iconThemes", "productIconThemes")


def unique_object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError
    return obj


def mapping(value):
    if not isinstance(value, dict):
        raise ValueError
    return value


def entries(parent, name, single=False):
    values = parent.get(name, [])
    if single and isinstance(values, dict):
        yield name, values
        return
    if not isinstance(values, list):
        raise ValueError
    for i, value in enumerate(values):
        yield f"{name}[{i}]", mapping(value)


def icons(field, icon):
    if isinstance(icon, dict):
        for variant in ("light", "dark"):
            yield field + "." + variant, icon.get(variant)
    elif not (isinstance(icon, str) and icon.startswith("$(") and icon.endswith(")")):
        yield field, icon


def references(manifest):
    c = mapping(mapping(manifest).get("contributes", {}))
    for name in PATH_GROUPS:
        for field, item in entries(c, name):
            yield field + ".path", item.get("path")
    for field, item in entries(c, "jsonValidation", single=True):
        url = item.get("url")
        if not isinstance(url, str) or url.startswith("./"):
            yield field + ".url", url
    for name in ("languages", "commands"):
        for field, item in entries(c, name, single=name == "commands"):
            if name == "languages" and "configuration" in item:
                yield field + ".configuration", item["configuration"]
            if "icon" in item:
                yield from icons(field + ".icon", item["icon"])
    containers = mapping(c.get("viewsContainers", {}))
    for name in ("activitybar", "panel", "secondarySidebar"):
        for field, item in entries(containers, name):
            if "icon" in item:
                yield from icons("viewsContainers." + field + ".icon", item["icon"])


def regular(info):
    mode = stat.S_IFMT(info.external_attr >> 16)
    return (not info.is_dir() and info.orig_filename == info.filename
            and not info.flag_bits & 1 and mode in (0, stat.S_IFREG))


def diagnose(path, index):
    if not isinstance(path, str) or not path.strip():
        return "invalid-path"
    parts = path.split("/")
    if (any(ch in path for ch in ("\\", ":", "\0"))
            or any(part in ("", "..") for part in parts) or parts[-1] == "."):
        return "nonportable-path"
    target = "extension/" + "/".join(p for p in parts if p != ".")
    matches = index.get(target.casefold(), [])
    if not matches:
        return "missing"
    if len(matches) != 1:
        return "ambiguous"
    info = matches[0]
    if info.filename != target:
        return "case-mismatch"
    if not regular(info):
        return "unsupported-entry"
    if not info.file_size:
        return "empty"
    return None


def audit(filename, show_paths=False):
    with zipfile.ZipFile(filename) as archive:
        index = defaultdict(list)
        for info in archive.infolist():
            index[info.filename.casefold()].append(info)
        manifest = index["extension/package.json"]
        if (len(manifest) != 1 or manifest[0].filename != "extension/package.json"
                or manifest[0].compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
                or not regular(manifest[0]) or manifest[0].file_size > LIMIT):
            raise ValueError
        with archive.open(manifest[0]) as stream:
            data = stream.read(LIMIT + 1)
        if len(data) > LIMIT:
            raise ValueError
        doc = json.loads(data.decode("utf-8-sig"), object_pairs_hook=unique_object)
        findings = []
        checked = 0
        for field, path in references(doc):
            checked += 1
            problem = diagnose(path, index)
            if problem:
                row = {"field": "contributes." + field, "reason": problem}
                if show_paths and isinstance(path, str):
                    row["path"] = path
                findings.append(row)
        return {"checked": checked, "findings": findings}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("vsix")
    parser.add_argument("--json", action="store_true", help="emit a JSON object")
    parser.add_argument("--show-paths", action="store_true", help="include declared paths")
    args = parser.parse_args(argv)
    try:
        report = audit(args.vsix, args.show_paths)
        status = int(bool(report["findings"]))
    except (OSError, ValueError, zipfile.BadZipFile, RuntimeError, EOFError, zlib.error,
            OverflowError, NotImplementedError):
        report = {"error": "Cannot read VSIX or supported manifest structure"}
        status = 2
    if args.json:
        print(json.dumps(report))
    elif status == 2:
        print(report["error"])
    else:
        for row in report["findings"]:
            detail = " " + json.dumps(row["path"]) if "path" in row else ""
            print(row["field"], row["reason"] + detail)
        print(f"Checked {report['checked']} references, {len(report['findings'])} findings")
    return status


if __name__ == "__main__":
    raise SystemExit(main())
