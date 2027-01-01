# Security record

[Project overview](../../README.md) · [Vulnerability check](../specification/development.md#vulnerability-check) ·
[Requirements PKG-6, PKG-7](../specification/requirements.md#11-releases-and-integrity)

The critical vulnerabilities that remain after the [vulnerability check](../specification/development.md#vulnerability-check):
every image is its latest official release and every lock-file pin that a fix exists for is updated, so only a custom
patch or upstream's next release could fix them. High, medium and low findings are not recorded here; the scan's
`summary.md` in `data/vulnerability-scan/` lists them.

Each entry has its timestamp and timezone, the scanned state, the Grype version and database, and per finding the
image or lock file, the vulnerability, the package and why no update fixes it. The newest entry comes first.
