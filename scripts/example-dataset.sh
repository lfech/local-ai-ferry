#!/usr/bin/env bash
# Assemble the example dataset source "neorv32" for Luntu's Prepare job: one subfolder of [research.ui] sources_dir
# with a mix of the formats the conversion supports. Sources (all public, permissive licences):
#   - NEORV32 RISC-V processor v1.13.9: VHDL/Verilog RTL, C/assembly software, AsciiDoc docs (BSD-3-Clause)
#   - neorv32-setups at a pinned commit: FPGA setups with TCL, XDC, QSF, PCF, SDC (BSD-3-Clause)
#   - The NEORV32 datasheet and user guide as PDF and the rendered HTML site (BSD-3-Clause)
#   - The RISC-V ISA manual as PDF and EPUB (CC-BY-4.0)
#   - CSV tables extracted from the datasheet HTML
#   - Office files (DOCX, ODT, RTF, DOC, XLSX, ODS, XLS, PPTX) derived from the documentation with LibreOffice,
#     when a loaf/dataprep image is given (it carries LibreOffice)
#
# Usage: scripts/example-dataset.sh [TARGET_DIR] [DATAPREP_IMAGE]
#   TARGET_DIR      default: data/datasets/neorv32 (the default sources_dir of a project)
#   DATAPREP_IMAGE  optional, such as loaf/dataprep:latest; without it the office files are skipped
# Needs git, curl, tar and python3, and internet access. The result is about 35 MB.
set -euo pipefail

TARGET=${1:-data/datasets/neorv32}
DATAPREP=${2:-}
NEORV32_TAG=v1.13.9
SETUPS_COMMIT=735be589a386a23b920219f6f826e131bc2a8a67
# The project publishes its documentation only as a moving "nightly" release; it showed v1.13.9 on 2026-12-18.
DOCS_URL=https://github.com/stnolting/neorv32/releases/download/nightly_release
RISCV_TAG=riscv-isa-release-eb062f1-2026-12-18
RISCV_URL=https://github.com/riscv/riscv-isa-manual/releases/download/$RISCV_TAG

if [ -e "$TARGET" ]; then
    echo "$TARGET exists; remove it first." >&2
    exit 1
fi
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT
mkdir -p "$TARGET"/{code,setups,documentation/{pdf,html,epub,tables,office}}

echo "Code: neorv32 $NEORV32_TAG"
git -c advice.detachedHead=false clone -q --depth 1 --branch "$NEORV32_TAG" https://github.com/stnolting/neorv32.git "$WORK/neorv32"
tar -C "$WORK/neorv32" --exclude=.git -c . | tar -C "$TARGET/code" -x

echo "Setups: neorv32-setups ${SETUPS_COMMIT:0:12}"
git init -q "$WORK/setups"
git -C "$WORK/setups" fetch -q --depth 1 https://github.com/stnolting/neorv32-setups.git "$SETUPS_COMMIT"
git -C "$WORK/setups" -c advice.detachedHead=false checkout -q FETCH_HEAD
tar -C "$WORK/setups" --exclude=.git -c . | tar -C "$TARGET/setups" -x

echo "Documentation: NEORV32 datasheet, user guide and site; RISC-V ISA manual"
curl -fsSL -o "$TARGET/documentation/pdf/NEORV32-datasheet.pdf" "$DOCS_URL/NEORV32-nightly.pdf"
curl -fsSL -o "$TARGET/documentation/pdf/NEORV32-user-guide.pdf" "$DOCS_URL/NEORV32_UserGuide-nightly.pdf"
curl -fsSL -o "$WORK/site.tar.gz" "$DOCS_URL/NEORV32-SITE-nightly.tar.gz"
# The datasheet and user guide pages with their figures; the generated API reference (sw/) is left out.
tar -C "$TARGET/documentation/html" -xzf "$WORK/site.tar.gz" --exclude='./sw' --exclude='./sw/*'
curl -fsSL -o "$TARGET/documentation/pdf/riscv-spec.pdf" "$RISCV_URL/riscv-spec.pdf"
curl -fsSL -o "$TARGET/documentation/epub/riscv-spec.epub" "$RISCV_URL/riscv-spec.epub"

echo "Tables: CSV from the datasheet HTML"
python3 -I - "$TARGET/documentation/html/index.html" "$TARGET/documentation/tables" <<'PY'
import csv, html.parser, pathlib, re, sys

class Tables(html.parser.HTMLParser):
    def __init__(self):
        super().__init__()
        self.tables, self.row, self.cell, self.depth, self.caption = [], None, None, 0, None
    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self.depth += 1
            if self.depth == 1:
                self.tables.append({"caption": "", "rows": []})
        elif self.depth == 1 and tag == "caption":
            self.caption = ""
        elif self.depth == 1 and tag == "tr":
            self.row = []
        elif self.depth == 1 and tag in ("td", "th"):
            self.cell = ""
    def handle_endtag(self, tag):
        if tag == "table":
            self.depth -= 1
        elif self.depth == 1 and tag == "caption" and self.caption is not None:
            self.tables[-1]["caption"], self.caption = self.caption.strip(), None
        elif self.depth == 1 and tag in ("td", "th") and self.cell is not None and self.row is not None:
            self.row.append(" ".join(self.cell.split()))
            self.cell = None
        elif self.depth == 1 and tag == "tr" and self.row is not None:
            if self.row:
                self.tables[-1]["rows"].append(self.row)
            self.row = None
    def handle_data(self, data):
        if self.caption is not None:
            self.caption += data
        elif self.cell is not None:
            self.cell += data

source, target = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
parser = Tables()
parser.feed(source.read_text(encoding="utf-8"))
written = 0
for table in parser.tables:
    if len(table["rows"]) < 4 or written >= 25:
        continue
    name = re.sub(r"[^a-z0-9]+", "-", (table["caption"] or f"table {written + 1}").lower()).strip("-")[:60]
    with open(target / f"{written + 1:02d}-{name}.csv", "w", newline="", encoding="utf-8") as out:
        csv.writer(out).writerows(table["rows"])
    written += 1
print(f"  {written} tables")
PY

if [ -n "$DATAPREP" ]; then
    echo "Office files: LibreOffice in $DATAPREP"
    doc="$TARGET/documentation"
    mkdir -p "$WORK/in"
    cp "$doc/html/ug/index.html" "$WORK/in/NEORV32-user-guide.html"
    cp "$doc/tables/"*.csv "$WORK/in/"
    cp "$doc/pdf/NEORV32-user-guide.pdf" "$WORK/in/slides.pdf"
    convert() {  # FORMAT FILTER_OPTIONS FILES...
        local format=$1; shift
        docker run --rm --network none --user "$(id -u):$(id -g)" -e HOME=/tmp -v "$WORK/in:/in" -w /in \
            --entrypoint soffice "$DATAPREP" --headless --convert-to "$format" --outdir /in/out "$@" >/dev/null
    }
    # HTML opens as a Writer/Web document, which needs the export filter named.
    convert "docx:MS Word 2007 XML" NEORV32-user-guide.html
    convert "odt:writer8" NEORV32-user-guide.html
    convert "rtf:Rich Text Format" NEORV32-user-guide.html
    convert "doc:MS Word 97" NEORV32-user-guide.html
    tables=(); for file in "$WORK"/in/0[1-3]-*.csv; do tables+=("$(basename "$file")"); done
    convert xlsx "${tables[@]:0:1}"
    convert ods "${tables[@]:1:1}"
    convert xls "${tables[@]:2:1}"
    convert pptx --infilter=impress_pdf_import slides.pdf
    mkdir -p "$doc/office"
    cp "$WORK/in/out/"* "$doc/office/"
else
    echo "Office files: skipped (no loaf/dataprep image given)"
    rmdir "$TARGET/documentation/office"
fi

cat > "$TARGET/SOURCES.md" <<EOF
# Example dataset source: NEORV32

Assembled by scripts/example-dataset.sh on $(date -u +%Y-%m-%d) for Luntu's Prepare job.

| Folder | Source | Licence |
| --- | --- | --- |
| code/ | https://github.com/stnolting/neorv32 tag $NEORV32_TAG | BSD-3-Clause (code/LICENSE) |
| setups/ | https://github.com/stnolting/neorv32-setups commit $SETUPS_COMMIT | BSD-3-Clause (setups/LICENSE) |
| documentation/pdf/NEORV32-*.pdf, html/ | $DOCS_URL (nightly, v1.13.9 on 2026-12-18) | BSD-3-Clause |
| documentation/pdf/riscv-spec.pdf, epub/ | https://github.com/riscv/riscv-isa-manual release $RISCV_TAG | CC-BY-4.0 |
| documentation/tables/ | CSV extracted from documentation/html/index.html | BSD-3-Clause |
| documentation/office/ | Derived from the user guide HTML, the tables and the user guide PDF with LibreOffice | BSD-3-Clause |

SHA-256 of the downloaded documents:

\`\`\`
$(cd "$TARGET/documentation" && sha256sum pdf/* epub/*)
\`\`\`
EOF
du -sh "$TARGET"
find "$TARGET" -type f | sed 's/.*\///; s/.*\.//' | sort | uniq -c | sort -rn | head -30
