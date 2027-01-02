# ToDo list for development

## Core functionality

License automation (author approval 2027-01-01), after the upstream image upgrade, in this order; shaped by the
license review's gap list:

1. Consistency tests in `loaf test`: the versions in `THIRD_PARTY_NOTICES.txt`, Luntu's licenses page, the tested
   versions in `configuration.md` and `docs/loaf/images.md` match the pins in `config.py` and the Dockerfiles.
2. License inventory and policy: Syft beside Grype in `scripts/vulnerability-scan.py` (SBOM with licenses per image
   and for the lock files), and a policy file that classes each license (permissive, weak and strong copyleft, AGPL,
   not redistributable, unknown = fail) with its duty.
3. Source manifest in exports: the package list of each image stored at build time; `loaf export` adds a
   `SOURCES.md` with exact versions, source links (`snapshot.debian.org`, upstream tags) and the written offer.
4. License texts in the recipes: copy the texts that `docs/loaf/images.md` 4.2 lists as missing into
   `/usr/share/doc/<name>/` of each image, then shorten that table; a test keeps them present.

## v0.20.0

Findings of an outside code review of v0.18.0 (2027-01-02), each checked against the code:

1. Model archives: `validate_model_layers` in `transfer.py` checks that each layer blob exists and has its declared
   size, but does not hash it against its `sha256:` name; only the manifest blobs are hashed. The archive's own
   member hashes catch corruption, not a crafted archive with consistent outer hashes. Hash every config and layer
   blob while it streams through the validation, and refuse a mismatch before Docker state changes.
2. MS-SWIFT arguments fail open on a new worker image: the runner takes the accepted arguments from the image's
   schema, and `jobs.py` refuses by a list (`REFUSED`, `REFUSED_PREFIXES`). An argument that a newer MS-SWIFT adds,
   also through a pin chosen on Luntu's Images page, is accepted without review. The classified fixture of
   `SchemaClassificationTests` guards this only in the tests, and its image check skips when `loaf/swift:rx` is
   missing, as in the v0.18.0 run. Accept only the arguments that the reviewed classification names `safe`,
   `path` or `restricted`, refuse unclassified ones with a reason, and make the image check build or find its image
   (Test images step) instead of skipping.
3. Non-finite numbers in job arguments: `coerce()` in `jobs.py` refuses NaN and infinity for `float` fields, but its
   `list` branch and the `json` check of `eval_generation_config` accept them; `{"temperature": NaN}` passes
   `validate_arguments()`. Refuse non-finite numbers recursively in lists and JSON values, and the constants `NaN`
   and `Infinity` when the request body is parsed.
4. Plain exports by default: `[transfer] encrypt_exports` is off, and an export that leaves the host can hold chats,
   accounts' hashes, datasets and terminals. Decide with the author: encrypt by default, or ask in `loaf export` and
   Luntu's dialog when a plain export holds such parts (CFG-5, BAK-4).
5. Release artifacts: the badge run tests the release commit's working tree with locally built images; the Release
   workflow only rehearses an offline handoff with the executable and the Debian package. Run the docker part, at
   least, against the installed wheel, executable and Debian package of the draft before it is published, and record
   it in the verification record.

## Future functionality

[Development record](../records/development.md)
