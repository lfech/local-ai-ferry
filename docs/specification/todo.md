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

## Future functionality

[Development record](../records/development.md)
