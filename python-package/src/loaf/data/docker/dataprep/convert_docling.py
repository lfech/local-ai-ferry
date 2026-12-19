"""Convert documents to Markdown with Docling (RUI-15): `convert_docling.py JOBS.json OUTDIR`.

Runs in the Docling environment of the image, offline: the models are those of DOCLING_ARTIFACTS_PATH. JOBS.json is a
list of `{index, path, name}`; the Markdown of each file is written to OUTDIR/INDEX.md, and one line per file is printed
as JSON (`{"index", "ok", "reason", "chars"}`) when the file is done. A failing file does not stop the others. Legacy
Office files go through LibreOffice first; an EPUB is read from its XHTML chapters.
"""

import csv
import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

LEGACY = {"doc": "docx", "docm": "docx", "odt": "docx", "fodt": "docx", "rtf": "docx",
          "xls": "xlsx", "xlsm": "xlsx", "ods": "xlsx", "fods": "xlsx",
          "ppt": "pptx", "pptm": "pptx", "odp": "pptx", "fodp": "pptx"}
HTML_ALIASES = {"xhtml"}
MARKDOWN_ALIASES = {"markdown", "mdown", "mkd"}
# The export filter named explicitly: a file LibreOffice opens as a Writer/Web document (an ODT or DOC saved from
# HTML) has no default filter for a bare "docx".
FILTERS = {"docx": "MS Word 2007 XML", "xlsx": "Calc Office Open XML", "pptx": "Impress Office Open XML"}
MAX_PAGES = 1000
MAX_BYTES = 200 << 20
MAX_EPUB_BYTES = 100 << 20


def libreoffice(source: str, work: Path) -> str:
    """The legacy file converted to its modern format inside work; raises RuntimeError when LibreOffice fails."""
    ending = LEGACY[source.rsplit(".", 1)[-1].lower()]
    out = work / "lo"
    out.mkdir(exist_ok=True)
    command = ["soffice", "--headless", "--norestore", f"-env:UserInstallation=file://{work}/profile",
               "--convert-to", f"{ending}:{FILTERS[ending]}", "--outdir", str(out), source]
    done = subprocess.run(command, capture_output=True, text=True, timeout=300)
    results = list(out.glob(f"*.{ending}"))
    if done.returncode or not results:
        raise RuntimeError("LibreOffice could not convert the file")
    return str(results[0])


def epub_chapters(source: str, work: Path) -> list[str]:
    """The XHTML chapters of an EPUB, in archive order, written to work (an EPUB is a ZIP of XHTML files)."""
    paths = []
    with zipfile.ZipFile(source) as archive:
        members = [m for m in archive.infolist() if m.filename.lower().endswith((".xhtml", ".html", ".htm"))
                   and not m.is_dir()]
        if sum(m.file_size for m in members) > MAX_EPUB_BYTES:
            raise RuntimeError("the EPUB is larger than 100 MiB unpacked")
        for number, member in enumerate(sorted(members, key=lambda m: m.filename)):
            path = work / f"chapter-{number:04d}.html"
            path.write_bytes(archive.read(member))
            paths.append(str(path))
    if not paths:
        raise RuntimeError("the EPUB has no XHTML chapters")
    return paths


def alias(source: str, work: Path, ending: str) -> str:
    """A copy with the ending Docling recognizes, for equivalent formats such as XHTML or Markdown variants."""
    target = work / f"document.{ending}"
    shutil.copyfile(source, target)
    return str(target)


def tsv_to_csv(source: str, work: Path) -> str:
    """A tab-separated table as a CSV file, so Docling's CSV reader can turn it into a Markdown table."""
    target = work / "table.csv"
    with open(source, encoding="utf-8-sig", newline="") as stream, open(target, "w", encoding="utf-8", newline="") as out:
        reader, writer = csv.reader(stream, delimiter="\t"), csv.writer(out)
        for row in reader:
            writer.writerow(row)
    return str(target)


def make_converter(device: str):
    from docling.datamodel.accelerator_options import AcceleratorOptions
    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import PdfPipelineOptions
    from docling.document_converter import DocumentConverter, ImageFormatOption, PdfFormatOption

    options = PdfPipelineOptions(do_ocr=True, accelerator_options=AcceleratorOptions(device=device),
                                 artifacts_path=os.environ["DOCLING_ARTIFACTS_PATH"])
    return DocumentConverter(format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=options),
                                             InputFormat.IMAGE: ImageFormatOption(pipeline_options=options)})


def markdown(converter, path: str) -> str:
    result = converter.convert(path, max_num_pages=MAX_PAGES, max_file_size=MAX_BYTES)
    return result.document.export_to_markdown()


def convert_one(converter, source: str, work: Path) -> str:
    ending = source.rsplit(".", 1)[-1].lower()
    if ending == "epub":
        return "\n\n".join(markdown(converter, chapter) for chapter in epub_chapters(source, work))
    if ending in LEGACY:
        source = libreoffice(source, work)
    if ending in HTML_ALIASES:
        source = alias(source, work, "html")
    elif ending in MARKDOWN_ALIASES:
        source = alias(source, work, "md")
    elif ending == "tsv":
        source = tsv_to_csv(source, work)
    return markdown(converter, source)


def main(jobs_path: str, out: str) -> None:
    jobs = json.loads(Path(jobs_path).read_text(encoding="utf-8"))
    converter = make_converter(os.environ.get("LOAF_DATAPREP_DEVICE", "cpu"))
    for job in jobs:
        with tempfile.TemporaryDirectory(prefix="convert-") as scratch:
            try:
                text = convert_one(converter, job["path"], Path(scratch))
                ok, reason = bool(text.strip()), "" if text.strip() else "no text found"
            except Exception as exc:  # one file never stops the batch
                text, ok, reason = "", False, f"{type(exc).__name__}: {str(exc)[:200]}"
        if ok:
            Path(out, f"{job['index']}.md").write_text(text, encoding="utf-8")
        print(json.dumps({"index": job["index"], "ok": ok, "reason": reason, "chars": len(text)}), flush=True)


if __name__ == "__main__":
    main(*sys.argv[1:3])
