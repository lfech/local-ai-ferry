<div class="page">
	<h1>Licenses</h1>
	<p class="muted">Local AI Ferry is open source. Third-party components keep their own licenses.</p>

	<div class="card stack">
		<h2>Local AI Ferry</h2>
		<p class="small">BSD 3-Clause License — Copyright (c) 2026 Lukas Fechner</p>
		<pre class="license">Redistribution and use in source and binary forms, with or without modification,
are permitted provided that the following conditions are met:

1. Redistributions of source code must retain the above copyright notice,
   this list of conditions and the following disclaimer.
2. Redistributions in binary form must reproduce the above copyright notice,
   this list of conditions and the following disclaimer in the documentation
   and/or other materials provided with the distribution.
3. Neither the name of the copyright holder nor the names of its contributors
   may be used to endorse or promote products derived from this software
   without specific prior written permission.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS" AND
ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE IMPLIED
WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE
DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE LIABLE
FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL
DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR
SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER
CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY,
OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE
OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.</pre>
	</div>

	<div class="card stack">
		<h2>Third-party components</h2>
		<p class="small">LoAF bundles or runs components with their own license terms, including Ollama, Open WebUI, SearXNG, MCPO, OpenLIT and OpenTelemetry, MS-SWIFT, vLLM, PyTorch/Transformers, Data-Juicer/Docling, Debian packages and the JavaScript libraries of the Luntu interface. Their notices ship with the source tree and the packaged release (<span class="mono">THIRD_PARTY_NOTICES.txt</span>).</p>
		<p class="small muted">Commercial use: see <span class="mono">docs/commercial-use.md</span> in the source tree.</p>
	</div>
</div>

<style>
	.stack { display: grid; gap: 8px; }
	h2 { font-size: 15px; margin: 0; }
	.license { white-space: pre-wrap; font-size: 12px; line-height: 1.5; margin: 0; background: var(--bg-sunk); padding: 12px; border-radius: 8px; }
</style>
