# Commercial use and redistribution

[Project overview](README.md) · [Project license](https://github.com/lfech/local-ai-ferry/blob/v0.11.0/LICENSE.txt) ·
[Third-party notices](https://github.com/lfech/local-ai-ferry/blob/v0.11.0/THIRD_PARTY_NOTICES.txt)

> ⚠️ **AI disclaimer and human review.**\
> AI assisted with preparing and checking this guidance for informational
> use only. Always cross-check it against the original license texts, any
> agreements covering your organization, and the exact versions and
> contents you intend to use or deliver. Have a qualified person review
> the conclusions before relying on them.

This assessment covers the Local AI Ferry 0.6.0 working-tree standalone
and Debian artifacts inspected on 2026-11-29, the tagged release build
workflow, and the default deployment recipes. The third-party terms depend
on the components you actually use or ship. Published assets and individual
container layers, model files, and customer backups were outside this check.

## Company-internal commercial production use

**Finding.** The reviewed terms allow a company to run Local AI Ferry
internally. The project's BSD 3-Clause license permits commercial use.
The standalone runtime contains Berkeley DB 6.0.19 under Sleepycat.
Its source-provision condition applies when redistributing the software.
A company can keep its own code private while running the reviewed MPL
and LGPL components internally.
Check transfers to customers, contractors, and separate legal entities
against the redistribution section. [Project license](https://github.com/lfech/local-ai-ferry/blob/v0.11.0/LICENSE.txt) ·
[Berkeley DB license](https://github.com/astral-sh/python-build-standalone/blob/20261110/LICENSE.bdb.txt) ·
[Mozilla MPL FAQ](https://www.mozilla.org/en-US/MPL/2.0/FAQ/) ·
[GNU LGPL 3.0](https://www.gnu.org/licenses/lgpl-3.0.html)

Open WebUI v0.13.4 allows internal business use with its branding visible.
The default Loaf recipe adds connections and startup configuration and
preserves the upstream branding. A branding change needs a license
exception or permission. For example, the license has an exception for
deployments of at most 50 individuals with direct access in any rolling
30-day period. Confirm the conditions before changing the name, logo, or
other branding. [Open WebUI v0.13.4 license](https://github.com/open-webui/open-webui/blob/v0.13.4/LICENSE)

**Optional Tether integration.** `loaf integration tether` prints
instructions and an upstream download link. A customer can connect a
Tether client it already obtained independently. The reviewed artifacts
carry only instructions and upstream references for Tether. If the
customer uses Tether in production, confirm that its existing Enterprise
License covers Tether and the applicable seats. The public personal-use
exception covers personal, non-commercial use on one's own behalf.
[Tether setup](open-webui.md#open-webui-tether) ·
[Tether upstream license](https://github.com/open-webui/tether/blob/main/LICENSE)

### Before internal production

- [ ] Record the actual WebUI image, Ollama image, model files, and optional
  extensions in the deployment. Check their licenses and applicable vendor
  agreements, including GPU drivers, CUDA, and any hosted services you enable.
- [ ] The optional SearXNG web search image is AGPL-3.0-or-later. Keep its
  license notice and meet the source-offer duties where you redistribute the
  image or a modified version. [Web search](web-search.md)
- [ ] Keep Open WebUI branding visible or document the applicable exception
  or written permission for the intended changes.
- [ ] For a deployment using Tether, have the customer confirm its production
  rights and seat coverage for its separately acquired client.
- [ ] Have a qualified person review the inventory again when changing a
  component, model, license, or deployment scope.

## Commercial redistribution

**Finding.** Commercial redistribution is possible subject to the
applicable terms. The current build provides license texts and several
matching source references. Review the exact deliverable and close the
source, attribution, and third-party redistribution items below before
representing it as cleared for customer delivery.

### What the build already provides

- The standalone `loaf --license` output matched the generated
  `LICENSE.txt`. It contains the project's BSD license and indexes the
  bundled notices and source locations. The runtime includes the notices,
  including Berkeley DB's Sleepycat terms, the MPL notices, LGPL and GPL
  texts for setuptools' vendored code, and the MIT notice for the shipped
  Open WebUI function examples. [Standalone license](releases.md#standalone-license)
- The inspected Debian package contains the same standalone executable,
  project copyright, and third-party notices. The tagged release workflow
  builds a source archive from Git and publishes it alongside the
  executables, Debian package, release wheel, full-text `LICENSE.txt`,
  and checksums. The local `loaf package` command builds from the working
  files and does not create that source archive. The release wheel and
  Debian package both carry the standalone runtime.
  [Local builds](releases.md#build-and-check-locally)
- The standard package carries deployment recipes, configuration, and
  instructions. An offline handoff can also carry actual image layers,
  model weights, host installers, prepared MCP tools, and the launcher.
  Those payloads add their own terms. [Backup contents](transfer.md#select-archive-types)

### Before commercial delivery

1. **Provide the matching source for the delivered executable.** Berkeley
   DB is linked into CPython's `_dbm` extension. Sleepycat requires
   redistribution with information on obtaining complete source for DB
   and accompanying software that uses it. Source must be included or
   available for at most the cost of distribution plus a nominal fee
   and freely redistributable under reasonable conditions. For each
   binary, wheel, Debian package, or backup carrying that executable,
   capture its exact Loaf source, upstream inputs, build scripts, and
   patches. Use the current source
   links and hashes to assemble and test a version-matched source delivery
   process. For local builds, capture the working files used. Confirm
   source availability for recipients, including offline handoffs.
   [Bundled Berkeley DB license](https://github.com/astral-sh/python-build-standalone/blob/20261110/LICENSE.bdb.txt) ·
   [Oracle licensing options](https://www.oracle.com/database/technologies/related/berkeleydb-downloads.html)
2. **Complete the attribution and source review for each format.** Scope
   the Debian copyright file's current blanket `Files: *` BSD entry to
   accurately account for third-party material, including the nested
   runtime and MIT function examples. Review the release wheel's notice
   presentation as well. Keep the required notices and disclaimers with
   each format. Obtain written permission before using the project's
   copyright holder or contributor names to imply endorsement. Check
   source provision for MPL-covered material, including
   certifi's certificate bundle, validate-pyproject, and any Python Build
   Standalone build files you distribute. Check LGPL-covered autocommand
   in the setuptools wheel. Apply the LGPL's combined-work requirements
   where applicable. [Project license](https://github.com/lfech/local-ai-ferry/blob/v0.11.0/LICENSE.txt) ·
   [Debian copyright format](https://www.debian.org/doc/packaging-manuals/copyright-format/1.0/) ·
   [MPL 2.0, section 3](https://www.mozilla.org/en-US/MPL/2.0/#distribution-of-software) ·
   [LGPL 3.0](https://www.gnu.org/licenses/lgpl-3.0.html)
3. **Audit the exact images, installers, and prepared tools being shipped.**
   Record image digests, OS packages, language runtimes, and resolved
   MCP dependencies. Retain required license files and provide source
   where the terms require it. In particular, the MCPO recipe copies Node
   and uv executables from other images without an explicit step copying
   their upstream notices. Verify the resulting image and add any missing
   notices. For the CUDA Ollama variants, verify redistribution eligibility
   and conditions for every NVIDIA library in the image and for any
   NVIDIA installers in the bundle. The Container Toolkit's Apache terms
   cover that project. CUDA libraries carry their own terms.
   [Backup contents](transfer.md#select-archive-types) ·
   [NVIDIA Container Toolkit license](https://github.com/NVIDIA/nvidia-container-toolkit/blob/main/LICENSE) ·
   [NVIDIA CUDA Toolkit terms](https://docs.nvidia.com/cuda/eula/index.html)
4. **Check the model, branding, and optional client rights.** The default
   IBM Granite GGUF is published under Apache 2.0. Verify each model and
   quantization you actually ship, retain its required notices, and
   document changes where required. For Open WebUI images, retain the
   upstream branding and notices unless the applicable terms permit the
   change. Keep Tether executables and installers out of the delivery
   unless you obtain separate redistribution rights. Customer-held copies
   can connect using the optional instructions.
   [Default model](https://huggingface.co/ibm-granite/granite-4.0-h-350m-GGUF) ·
   [Apache 2.0 license](https://www.apache.org/licenses/LICENSE-2.0) ·
   [Open WebUI v0.13.4 license](https://github.com/open-webui/open-webui/blob/v0.13.4/LICENSE) ·
   [Tether upstream license](https://github.com/open-webui/tether/blob/main/LICENSE)
5. **Verify from the recipient's copy.** Extract the actual package or
   backup and compare it with the component inventory. Verify that the
   required notices are visible and that recipients can obtain the
   matching source. Record the versions, checksums, and any permissions
   the delivery relies on.
