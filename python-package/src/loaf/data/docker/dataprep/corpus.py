"""Rows, inventory and report of a prepare job (RUI-15). Pure standard library, no Docker needed."""

import json

MIN_BYTES_SNIFF = 8192


def read_text(path: str) -> tuple[str | None, str]:
    """`(text, "")` of a UTF-8 text file, or `(None, reason)`."""
    try:
        with open(path, "rb") as stream:
            data = stream.read()
    except OSError as exc:
        return None, f"unreadable: {exc.strerror or exc}"
    if b"\0" in data[:MIN_BYTES_SNIFF]:
        return None, "binary content"
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return None, "not UTF-8 text"
    return (text, "") if text.strip() else (None, "empty file")


def row(path: str, text: str, sha256: str, kind: str, source: str) -> dict:
    return {"text": text, "path": path, "sha256": sha256, "type": kind, "source": source}


def with_path_line(path: str, text: str) -> str:
    """A code or text file's row text: its first line names the file. The line is added after the cleaning, so that
    two copies of one file in different folders still count as duplicates."""
    return f"// path: {path}\n{text}"


def jsonl_rows(path: str, relative: str, sha256: str, source: str) -> tuple[list[dict], str]:
    """The `text` rows of an existing JSONL file, or `([], reason)` when any line is no object with a text."""
    rows = []
    kind = relative.rsplit(".", 1)[-1].lower() if "." in relative else "jsonl"
    try:
        with open(path, encoding="utf-8") as stream:
            for number, line in enumerate(stream, 1):
                if not line.strip():
                    continue
                try:
                    value = json.loads(line)
                except ValueError:
                    return [], f"line {number} is not valid JSON"
                text = value.get("text") if isinstance(value, dict) else None
                if not isinstance(text, str) or not text.strip():
                    return [], f"line {number} has no text (only pt corpus rows are passed through)"
                rows.append(row(relative, text, sha256, kind, source))
    except (OSError, UnicodeDecodeError) as exc:
        return [], f"unreadable: {exc}"
    return (rows, "") if rows else ([], "no rows")


def notebook_text(path: str) -> tuple[str | None, str]:
    """The Markdown and code cells of a Jupyter notebook as text, without outputs, metadata or base64 attachments."""
    text, reason = read_text(path)
    if text is None:
        return None, reason
    try:
        value = json.loads(text)
    except ValueError:
        return None, "not a valid JSON notebook"
    cells = value.get("cells") if isinstance(value, dict) else None
    if not isinstance(cells, list):
        return None, "not a notebook (no cells)"
    parts = []
    for cell in cells:
        if not isinstance(cell, dict):
            continue
        source = cell.get("source")
        content = "".join(source) if isinstance(source, list) and all(isinstance(line, str) for line in source) \
            else source if isinstance(source, str) else ""
        if not content.strip():
            continue
        cell_type = cell.get("cell_type")
        if cell_type == "code":
            language, metadata = "", cell.get("metadata")
            if isinstance(metadata, dict):
                name = metadata.get("language")
                if not isinstance(name, str) and isinstance(metadata.get("vscode"), dict):
                    name = metadata["vscode"].get("languageId")
                if isinstance(name, str):
                    language = "".join(char for char in name if char.isalnum() or char in "_-+")[:20]
            parts.append(f"```{language}\n{content.rstrip()}\n```")
        elif cell_type in ("markdown", "raw"):
            parts.append(content.rstrip())
    if not parts:
        return None, "empty notebook"
    return "\n\n".join(parts), ""


def write_jsonl(path: str, rows) -> int:
    count = 0
    with open(path, "w", encoding="utf-8") as stream:
        for item in rows:
            stream.write(json.dumps(item, ensure_ascii=False) + "\n")
            count += 1
    return count


def read_jsonl(path: str) -> list[dict]:
    with open(path, encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]


def mark_unused(entries: list[dict], paths: dict[str, str]) -> None:
    """Set a file's route to `excluded` with the reason that `paths` gives for its relative path."""
    for entry in entries:
        if entry["path"] in paths:
            entry["route"], entry["reason"] = "excluded", paths[entry["path"]]


def count_routes(entries: list[dict]) -> dict:
    routes: dict[str, int] = {}
    for entry in entries:
        routes[entry["route"]] = routes.get(entry["route"], 0) + 1
    return routes


def build_report(source: str, entries: list[dict], *, secrets: list[dict], steps: list[dict], rows_out: int,
                 characters: int, tools: dict, device: str) -> dict:
    """The report beside the dataset: counts, reasons and the skipped files, never a secret value or a row."""
    reasons: dict = {}
    for entry in entries:
        if entry["reason"] and entry["route"] in ("excluded", "unsupported", "failed"):
            key = f"{entry['route']}: {entry['reason'].split(' (')[0]}"
            reasons[key] = reasons.get(key, 0) + 1
    skipped = [{"path": entry["path"], "route": entry["route"], "reason": entry.get("reason") or entry["route"]}
               for entry in sorted(entries, key=lambda item: item["path"])
               if entry["route"] in ("excluded", "unsupported", "failed")
               or (entry.get("reason") and not entry.get("rows"))]
    return {"layout": 1, "source": source, "device": device,
            "files": {"total": len(entries), "by_route": count_routes(entries), "by_reason": dict(sorted(reasons.items()))},
            "skipped": skipped,
            "secrets": {"dropped_files": sum(1 for item in secrets if item.get("dropped")), "findings": secrets},
            "cleaning": {"steps": steps}, "rows": rows_out, "characters": characters, "tools": tools}


def summary_lines(report: dict) -> list[str]:
    """The report as log lines for the run view."""
    routes = ", ".join(f"{name} {count}" for name, count in report["files"]["by_route"].items())
    lines = [f"files: {report['files']['total']} ({routes})"]
    lines += [f"  {reason}: {count}" for reason, count in report["files"]["by_reason"].items()]
    lines.append(f"skipped files: {len(report.get('skipped', []))}")
    lines += [f"  skipped: {item['path']}: {item['reason']}" for item in report.get("skipped", [])]
    lines.append(f"secret scan: {report['secrets']['dropped_files']} file(s) dropped, "
                 f"{len(report['secrets']['findings'])} finding(s)")
    lines += [f"cleaning {step['op']}: {step['before']} -> {step['after']} rows" for step in report["cleaning"]["steps"]]
    lines.append(f"result: {report['rows']} rows, {report['characters']} characters")
    return lines
