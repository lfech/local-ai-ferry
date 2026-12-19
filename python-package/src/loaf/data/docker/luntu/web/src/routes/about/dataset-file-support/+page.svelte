<div class="page">
	<h1>Dataset file support</h1>
	<p class="muted">What Luntu can train on directly and what Prepare turns into training data.</p>

	<div class="card stack">
		<h2>Uploaded or imported JSONL datasets</h2>
		<p class="small">Files with the <span class="mono">.jsonl</span> extension (one JSON object per line).</p>
		<ul class="small">
			<li><strong>messages</strong> or <strong>conversations</strong>: chat rows with roles; used by SFT, PT and evaluation.</li>
			<li><strong>query / response</strong>: paired fields with common aliases such as prompt/input/instruction/question/problem and answer/output/solution/completion; used by SFT and evaluation.</li>
			<li><strong>text</strong>: plain text rows for continued pre-training (PT).</li>
			<li><strong>Preference</strong>: rejected answers or rejected_messages beside a chosen answer; used by DPO preference tuning.</li>
		</ul>
		<p class="small muted">Direct training datasets must use a single format per file. A prepared source becomes a PT text corpus.</p>
	</div>

	<div class="card stack">
		<h2>Unprepared dataset archives</h2>
		<p class="small">Upload a <span class="mono">.tar</span>, <span class="mono">.tar.gz</span> or <span class="mono">.tgz</span> archive of a source folder; it is unpacked into the datasets Docker volume as a source and can then be prepared in the usual workflow. Archives may contain folders and regular files only (no links), and expand to at most 1 GiB.</p>
	</div>

	<div class="card stack">
		<h2>Source folders for Prepare</h2>
		<p class="small"><strong>Documents (Docling):</strong> PDF (with OCR), Office .doc/.docx/.docm/.xls/.xlsx/.xlsm/.ppt/.pptx/.pptm, OpenDocument .odt/.ods/.odp/.fodt/.fods/.fodp, .rtf, .html/.htm/.xhtml, Markdown .md/.markdown/.mdown/.mkd, AsciiDoc .adoc/.asciidoc, .csv/.tsv, .epub, and images .png/.jpg/.jpeg/.tif/.tiff/.bmp/.webp.</p>
		<p class="small"><strong>Text and code as-is:</strong> C/C++, Java/Kotlin/Scala, Go, Rust, Swift, Python, Ruby, PHP, Lua, R, Julia, Dart, JavaScript/TypeScript/Vue/Svelte/CSS, SQL, shell and PowerShell, assembly, VHDL/Verilog/SystemVerilog/Tcl/XDC/SDC/UCF/QSF, LaTeX, .txt, .rst, JSON/YAML/TOML/INI/XML/SVG, logs, diffs/patches, subtitles .srt/.vtt/.ass/.ssa, Org/Typst/Quarto/RMarkdown/TeXinfo/man, mail .eml/.mbox, infrastructure files .tf/.tfvars/.hcl/.service/.socket/.timer/.target/.psm1/.psd1, templates, and common extensionless names such as Makefile, Dockerfile, README, LICENSE and CMakeLists.txt.</p>
		<p class="small"><strong>JSONL pass-through:</strong> .jsonl, .ndjson and .jsonlines rows with a non-empty <span class="mono">text</span> field.</p>
		<p class="small"><strong>Notebooks:</strong> Jupyter .ipynb Markdown, code and raw cells (outputs, metadata and attachments are omitted).</p>
		<p class="small muted">Limits: text files up to 2 MiB, documents up to 200 MiB. Excluded: hidden and generated folders (.git, node_modules, vendor, third_party, build, dist, target, virtualenvs), minified/lock files, archives, media/fonts, binaries, symlinks and unknown formats.</p>
	</div>
</div>

<style>
	.stack { display: grid; gap: 8px; }
	h2 { font-size: 15px; margin: 0; }
	ul { margin: 0; padding-left: 18px; display: grid; gap: 3px; }
</style>
