"""Collect and route the files of one dataset source folder (RUI-15). Pure standard library, no Docker needed.

`collect` walks the folder without following a link, hashes every regular file and gives each one a route:
`docling` (documents and images for conversion), `text` (code and plain text, read as it is), `jsonl` (rows with a
`text` field, passed through), `excluded` (folders and files that are never training text), `unsupported` (binaries,
archives, media). The reason says why a file is not used; `failed` is set later, by the conversion.
"""

import hashlib
import os
from pathlib import PurePosixPath

DOCUMENT_SUFFIXES = {"pdf", "docx", "doc", "docm", "xlsx", "xls", "xlsm", "pptx", "ppt", "pptm", "odt", "ods", "odp",
                     "fodt", "fods", "fodp", "rtf", "html", "htm", "xhtml", "md", "markdown", "mdown", "mkd", "adoc",
                     "asciidoc", "csv", "tsv", "epub", "png", "jpg", "jpeg", "tif", "tiff", "bmp", "webp"}
# Legacy formats that LibreOffice converts to the modern format that Docling reads.
LEGACY_FORMATS = {"doc": "docx", "docm": "docx", "odt": "docx", "fodt": "docx", "rtf": "docx",
                  "xls": "xlsx", "xlsm": "xlsx", "ods": "xlsx", "fods": "xlsx",
                  "ppt": "pptx", "pptm": "pptx", "odp": "pptx", "fodp": "pptx"}
TEXT_SUFFIXES = {
    "c", "h", "cc", "cpp", "cxx", "hpp", "hh", "hxx", "cs", "java", "kt", "kts", "scala", "go", "rs", "swift", "m", "mm",
    "py", "pyi", "rb", "php", "pl", "pm", "lua", "r", "jl", "dart", "js", "mjs", "cjs", "jsx", "ts", "tsx", "vue",
    "svelte", "css", "scss", "sass", "less", "sql", "sh", "bash", "zsh", "fish", "ps1", "bat", "cmd", "asm", "s",
    "vhd", "vhdl", "v", "vh", "sv", "svh", "tcl", "xdc", "sdc", "ucf", "qsf", "tex", "ltx", "sty", "cls", "bib",
    "cmake", "mk", "make", "gradle", "proto", "graphql", "txt", "text", "rst", "json", "jsonc", "json5", "yaml", "yml",
    "toml", "ini", "cfg", "conf", "env", "properties", "xml", "xsd", "xsl", "svg", "log", "diff", "patch", "srt", "vtt",
    "ass", "ssa", "ipynb", "org", "typ", "qmd", "rmd", "texi", "man", "roff", "troff", "eml", "mbox", "el", "clj", "ex",
    "exs", "erl", "hs", "ml", "nim", "zig", "gd", "do", "ld", "lds", "dts", "dtsi", "kicad_sch", "kicad_pcb",
    "kicad_pro", "csproj", "sln", "gitignore", "editorconfig", "dockerfile", "containerfile", "tf", "tfvars", "hcl",
    "service", "socket", "timer", "target", "psm1", "psd1", "groovy", "fs", "fsx", "f90", "f95", "pas", "bas", "vb",
    "awk", "sed", "jinja", "j2", "hbs", "mustache", "erb", "cshtml", "razor", "nix"}
TEXT_NAMES = {"makefile", "dockerfile", "containerfile", "cmakelists.txt", "readme", "license", "copying", "authors",
              "changelog", "notice", "todo", "rakefile", "gemfile", "jenkinsfile", "vagrantfile", ".gitignore",
              ".editorconfig"}
ARCHIVE_SUFFIXES = {"zip", "tar", "gz", "tgz", "bz2", "xz", "7z", "rar", "zst", "jar", "war", "whl", "deb", "rpm", "iso",
                    "img", "dmg", "apk"}
MEDIA_SUFFIXES = {"mp3", "wav", "flac", "ogg", "mp4", "mkv", "avi", "mov", "webm", "gif", "ico", "psd", "ttf", "otf",
                  "woff", "woff2", "eot"}
BINARY_SUFFIXES = {"exe", "dll", "so", "o", "a", "obj", "class", "pyc", "bin", "dat", "db", "sqlite", "pdb", "lib",
                   "elf", "hex", "mem", "bit", "sof", "pof", "jed", "gds", "gbr", "step", "stp", "dwg", "dxf"}
# Folders that hold other people's code, version control data or build output.
EXCLUDED_FOLDERS = {".git", ".hg", ".svn", "node_modules", "vendor", "third_party", "third-party", "thirdparty",
                    "build", "dist", "target", "__pycache__", ".venv", "venv", ".tox", ".mypy_cache", ".pytest_cache",
                    ".gradle", ".idea", ".vscode", "bower_components", ".next", ".nuxt", ".cache", "coverage"}
GENERATED_NAMES = {"package-lock.json", "yarn.lock", "pnpm-lock.yaml", "poetry.lock", "cargo.lock", "composer.lock",
                   "gemfile.lock", "go.sum", "uv.lock"}
MAX_TEXT_BYTES = 2 << 20
MAX_DOCUMENT_BYTES = 200 << 20
ROUTES = ("docling", "text", "jsonl", "excluded", "unsupported", "failed")


def suffix(name: str) -> str:
    return name.rsplit(".", 1)[-1].lower() if "." in name.strip(".") else ""


def classify(relative: str, size: int) -> tuple[str, str]:
    """`(route, reason)` of a file by its relative path and size; the reason is empty for a usable file."""
    path = PurePosixPath(relative)
    folder = next((part for part in path.parts[:-1] if part.lower() in EXCLUDED_FOLDERS
                   or part.lower().startswith("cmake-build")), None)
    if folder:
        return "excluded", f"inside the folder {folder}"
    name, ending = path.name.lower(), suffix(path.name)
    if name in GENERATED_NAMES or name.endswith((".min.js", ".min.css", ".map")):
        return "excluded", "generated or minified file"
    if ending in {"jsonl", "ndjson", "jsonlines"}:
        return "jsonl", ""
    if ending in DOCUMENT_SUFFIXES:
        return ("unsupported", "larger than 200 MiB") if size > MAX_DOCUMENT_BYTES else ("docling", "")
    if ending in TEXT_SUFFIXES or name in TEXT_NAMES or (not ending and name in TEXT_NAMES):
        return ("excluded", "larger than 2 MiB, likely generated") if size > MAX_TEXT_BYTES else ("text", "")
    if ending in ARCHIVE_SUFFIXES:
        return "unsupported", "archive"
    if ending in MEDIA_SUFFIXES:
        return "unsupported", "media or font file"
    if ending in BINARY_SUFFIXES:
        return "unsupported", "binary file"
    return "unsupported", "unknown file type"


def sha256_of(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def excluded_folder(name: str) -> bool:
    return name.lower() in EXCLUDED_FOLDERS or name.lower().startswith("cmake-build")


def collect(root: str) -> list[dict]:
    """Every file below root as `{path, size, sha256, route, reason}`, sorted by path. A link is listed as excluded and
    never followed, so nothing outside root is read; an excluded folder is listed once, with a trailing slash, and not
    entered."""
    entries = []
    for folder, folders, names in os.walk(root, followlinks=False):
        relative_folder = os.path.relpath(folder, root).replace(os.sep, "/")
        prefix = "" if relative_folder == "." else relative_folder + "/"
        kept = []
        for name in sorted(folders):
            if os.path.islink(os.path.join(folder, name)):
                names.append(name)
            elif excluded_folder(name):
                entries.append({"path": f"{prefix}{name}/", "size": 0, "sha256": None, "route": "excluded",
                                "reason": "version control, dependency or build folder"})
            else:
                kept.append(name)
        folders[:] = kept
        for name in sorted(names):
            full = os.path.join(folder, name)
            entry: dict = {"path": prefix + name, "size": 0, "sha256": None, "route": "excluded", "reason": ""}
            try:
                if os.path.islink(full):
                    entry["reason"] = "symbolic link"
                elif not os.path.isfile(full):
                    entry["reason"] = "not a regular file"
                else:
                    entry["size"] = os.path.getsize(full)
                    entry["route"], entry["reason"] = classify(entry["path"], entry["size"])
                    # A file that is too large for its route is not read, and not worth the hashing time either.
                    entry["sha256"] = None if entry["route"] == "excluded" and entry["size"] > MAX_TEXT_BYTES else sha256_of(full)
            except OSError as exc:
                entry["route"], entry["reason"] = "unsupported", f"unreadable: {exc.strerror or exc}"
            entries.append(entry)
    return sorted(entries, key=lambda item: item["path"])
