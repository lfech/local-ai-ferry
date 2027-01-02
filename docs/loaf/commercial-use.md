# Commercial use and redistribution

[Project overview](../../README.md) · [Project license](../../LICENSE.txt) ·
[Third-party notices](../../THIRD_PARTY_NOTICES.txt)

> ⚠️ **AI disclaimer and human review.**\
> AI assisted with preparing and checking this guidance for informational
> use only. Always cross-check it against the original license texts, any
> agreements covering your organization, and the exact versions and
> contents you intend to use or deliver. Have a qualified person review
> the conclusions before relying on them.

This assessment covers the release build (standalone executable, wheel,
Debian package), the release workflow, the default deployment recipes and the
locally built images. The [verification record](../records/verification.md)
names the release and the date of its last check.
The third-party terms depend on the components you actually use or ship.
What a hand-over of images needs is in
[Images and licenses](images.md#4-passing-images-on-what-to-do-and-what-to-leave-out).

## Company-internal commercial production use

**Finding.** The reviewed terms allow a company to run Local AI Ferry
internally. The project's BSD 3-Clause license permits commercial use.
The standalone runtime leaves out CPython's `_dbm` module, the only part
of Python Build Standalone that contains Berkeley DB, so its Sleepycat
source duty does not apply. A company can keep its own code private while running the reviewed MPL
and LGPL components internally.
Check transfers to customers, contractors, and separate legal entities
against the redistribution section. [Project license](../../LICENSE.txt) ·
[Mozilla MPL FAQ](https://www.mozilla.org/en-US/MPL/2.0/FAQ/) ·
[GNU LGPL 3.0](https://www.gnu.org/licenses/lgpl-3.0.html)

Open WebUI v0.14.3 allows internal business use with its branding visible.
The default Loaf recipe adds connections and startup configuration and
preserves the upstream branding. A branding change needs a license
exception or permission. For example, the license has an exception for
deployments of at most 50 individuals with direct access in any rolling
30-day period. Confirm the conditions before changing the name, logo, or
other branding. [Open WebUI v0.14.3 license](https://github.com/open-webui/open-webui/blob/v0.14.3/LICENSE)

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
  agreements, including GPU drivers, CUDA, the NVIDIA Deep Learning
  Container License of the vLLM base, and any hosted services you enable.
  NVIDIA's parts may run only on NVIDIA GPUs.
- [ ] Subsidiaries, sister companies and contractors' own hosts are separate
  legal entities: a hand-over to them follows
  [Commercial redistribution](#commercial-redistribution).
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

- The standalone `loaf --license` output matches the generated
  `LICENSE.txt`. It contains the project's BSD license and indexes the
  bundled notices and source locations. The runtime includes the notices,
  including the MPL notices, LGPL and GPL texts for setuptools' vendored
  code, and the MIT notice for the shipped Open WebUI function examples.
  It carries no Berkeley DB. [Standalone license](releases.md#standalone-license)
- The Debian package contains the same standalone executable, the
  third-party notices and a copyright file whose stanzas name the MIT
  function examples and the licenses of the embedded runtime. The release
  workflow publishes the executable, Debian package, release wheel,
  full-text `LICENSE.txt`, SBOM and checksums; the source of each release
  is GitHub's archive of its tag. The release wheel and Debian package
  both carry the standalone runtime.
  [Local builds](releases.md#build-and-check-locally)
- The standard package carries deployment recipes, configuration, and
  instructions. An offline handoff can also carry actual image layers,
  model weights, host installers, prepared MCP tools, and the launcher.
  Those payloads add their own terms; the image layers carry GPL and LGPL
  packages of their Linux distributions, and what that means for a hand-over
  to another company is in [Images and licenses](images.md#4-passing-images-on-what-to-do-and-what-to-leave-out).
  [Archive types](transfer.md#select-archive-types)

### Before commercial delivery

1. **Keep the notices with each format.** Pass `LICENSE.txt` and
   `THIRD_PARTY_NOTICES.txt` on with the executable, wheel or Debian
   package. Obtain written permission before using the project's copyright
   holder or contributor names to imply endorsement. The MPL and LGPL parts
   of pip and setuptools travel as source with their texts; apply the
   LGPL's combined-work conditions where they apply. A local build with
   `loaf package` has no tag archive: keep the exact source you built it
   from. [Project license](../../LICENSE.txt) ·
   [MPL 2.0, section 3](https://www.mozilla.org/en-US/MPL/2.0/#distribution-of-software) ·
   [LGPL 3.0](https://www.gnu.org/licenses/lgpl-3.0.html)
2. **Prefer handing over loaf alone.** The recipient then builds or pulls
   the images from the upstreams and gets their terms from there. An export
   with images or installers makes you the distributor of every part in
   them.
3. **For images, follow [Images and licenses, section 4](images.md#4-passing-images-on-what-to-do-and-what-to-leave-out).**
   It lists the license texts that the images lack, the package list
   and written source offer for the GPL, LGPL, AGPL and MPL parts, and what
   to leave out: Tether, the NVIDIA-based images whose terms forbid or limit
   passing them on, the NLTK data without a stated license, and the
   `installers` archive type while it carries Berkeley DB.
   [NVIDIA CUDA Toolkit terms](https://docs.nvidia.com/cuda/eula/index.html) ·
   [NVIDIA Deep Learning Container License](https://developer.nvidia.com/ngc/nvidia-deep-learning-container-license)
4. **Check the model, branding, and optional client rights.** The default
   IBM Granite GGUF is published under Apache 2.0. Verify each model and
   quantization you actually ship, pass its license text and notices on
   with the weights, and document changes where required. For Open WebUI
   images, retain the upstream branding and copyright notice unless the
   applicable terms permit the change. Keep Tether executables and
   installers out of the delivery. Customer-held copies can connect using
   the optional instructions.
   [Default model](https://huggingface.co/ibm-granite/granite-4.0-h-350m-GGUF) ·
   [Apache 2.0 license](https://www.apache.org/licenses/LICENSE-2.0) ·
   [Open WebUI v0.14.3 license](https://github.com/open-webui/open-webui/blob/v0.14.3/LICENSE) ·
   [Tether upstream license](https://github.com/open-webui/tether/blob/main/LICENSE)
5. **Verify from the recipient's copy.** Extract the actual package or
   export and compare it with the component inventory. Verify that the
   required notices are visible and that recipients can obtain the
   matching source. Record the versions, checksums, and any permissions
   the delivery relies on.
