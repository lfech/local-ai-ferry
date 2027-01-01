// The overview of About, Licenses: what loaf bundles, builds on or downloads, with a link to each license. The project's
// THIRD_PARTY_NOTICES.txt stays the authoritative inventory; its components are all listed here (tests/test_package.py).
export interface Component { name: string; use: string; license: string; url: string; review?: string }
export interface Group { title: string; note?: string; items: Component[] }

export const THIRD_PARTY: Group[] = [
	{
		title: 'Chat, terminal and search',
		items: [
			{ name: 'Open WebUI', use: 'Chat interface', license: 'Open WebUI License', url: 'https://docs.openwebui.com/license/', review: 'Branding terms apply to use and redistribution.' },
			{ name: 'Open WebUI Tether', use: 'Optional desktop app, acquired separately', license: 'Proprietary', url: 'https://github.com/open-webui/tether/blob/main/LICENSE', review: 'Production use needs an Enterprise License.' },
			{ name: 'Open WebUI functions by Fu-Jie', use: 'Example functions', license: 'MIT', url: 'https://github.com/Fu-Jie/openwebui-extensions/blob/3c16fbf5effdbdd444b0bb4abd3907fab3c205c2/LICENSE' },
			{ name: 'Open Terminal', use: 'Terminal server', license: 'MIT', url: 'https://github.com/open-webui/open-terminal/blob/v0.17.20/LICENSE' },
			{ name: 'MCPO', use: 'MCP tools', license: 'MIT', url: 'https://github.com/open-webui/mcpo/blob/main/LICENSE' },
			{ name: 'SearXNG', use: 'Web search', license: 'AGPL-3.0-or-later', url: 'https://github.com/searxng/searxng/blob/master/LICENSE', review: 'Offer the source when you change it and serve it to others.' },
			{ name: 'CPython 3.14 in the SearXNG image', use: 'Web search', license: 'PSF-2.0', url: 'https://github.com/astral-sh/python-build-standalone/releases/tag/20261215' },
			{ name: 'Continue', use: 'Optional IDE integration', license: 'Apache-2.0', url: 'https://github.com/continuedev/continue/blob/main/LICENSE' }
		]
	},
	{
		title: 'Model serving',
		items: [
			{ name: 'Ollama', use: 'Chat models', license: 'MIT', url: 'https://github.com/ollama/ollama/blob/main/LICENSE' },
			{ name: 'vLLM', use: 'Research models', license: 'Apache-2.0', url: 'https://github.com/vllm-project/vllm/blob/v0.34.0/LICENSE' },
			{ name: 'llama.cpp', use: 'Model conversion and quantization', license: 'MIT', url: 'https://github.com/ggml-org/llama.cpp/blob/master/LICENSE' },
			{ name: 'AMD ROCm libraries', use: 'Serving on AMD cards', license: 'MIT, BSD, NCSA, LGPL', url: 'https://rocm.docs.amd.com/en/latest/about/license.html', review: 'Check the exact versions; libnuma and libelf are LGPL.' },
			{ name: 'NVIDIA Container Toolkit', use: 'GPU access of containers', license: 'Apache-2.0', url: 'https://github.com/NVIDIA/nvidia-container-toolkit/blob/main/LICENSE' },
			{ name: 'libnvidia-container', use: 'GPU access of containers', license: 'Apache-2.0', url: 'https://github.com/NVIDIA/libnvidia-container/blob/main/LICENSE' },
			{ name: 'NVIDIA drivers and CUDA', use: 'Serving and training on NVIDIA cards', license: 'NVIDIA EULA', url: 'https://docs.nvidia.com/cuda/eula/index.html', review: 'Proprietary terms, also for redistributed images.' }
		]
	},
	{
		title: 'Training and data preparation',
		items: [
			{ name: 'MS-SWIFT', use: 'Training and evaluation', license: 'Apache-2.0', url: 'https://github.com/modelscope/ms-swift/blob/main/LICENSE' },
			{ name: 'PyTorch', use: 'Training', license: 'BSD-3-Clause', url: 'https://github.com/pytorch/pytorch/blob/main/LICENSE' },
			{ name: 'Transformers', use: 'Training', license: 'Apache-2.0', url: 'https://github.com/huggingface/transformers/blob/main/LICENSE' },
			{ name: 'Liger-Kernel 0.8.7', use: 'Fused training kernels (GPU)', license: 'BSD-2-Clause', url: 'https://github.com/linkedin/Liger-Kernel/blob/v0.8.7/LICENSE', review: 'Its NOTICE file names code derived from Unsloth (Apache-2.0) and Triton (MIT).' },
			{ name: 'Docling', use: 'Reading documents', license: 'MIT', url: 'https://github.com/docling-project/docling/blob/main/LICENSE' },
			{ name: 'Data-Juicer', use: 'Cleaning text', license: 'Apache-2.0', url: 'https://github.com/datajuicer/data-juicer/blob/main/LICENSE' },
			{ name: 'Gitleaks', use: 'Finding secrets in sources', license: 'MIT', url: 'https://github.com/gitleaks/gitleaks/blob/master/LICENSE' },
			{ name: 'LibreOffice', use: 'Converting Office files', license: 'MPL-2.0', url: 'https://www.libreoffice.org/about-us/licenses/' }
		]
	},
	{
		title: 'Insight',
		items: [
			{ name: 'OpenLIT', use: 'Insight dashboards', license: 'Apache-2.0', url: 'https://github.com/openlit/openlit/blob/5edb5450efa6be8cd4270cac3efa00985bf82302/LICENSE' },
			{ name: 'Node.js in the OpenLIT image', use: 'Insight dashboards', license: 'MIT', url: 'https://github.com/nodejs/node/blob/v24.24.0/LICENSE' },
			{ name: 'OpenTelemetry Collector', use: 'Chat traces', license: 'Apache-2.0', url: 'https://github.com/open-telemetry/opentelemetry-collector-releases/blob/main/LICENSE' },
			{ name: 'ClickHouse', use: 'Insight database', license: 'Apache-2.0', url: 'https://github.com/ClickHouse/ClickHouse/blob/master/LICENSE' }
		]
	},
	{
		title: 'Luntu interface',
		items: [
			{ name: 'Svelte', use: 'Web interface', license: 'MIT', url: 'https://github.com/sveltejs/svelte/blob/main/LICENSE.md' },
			{ name: 'SvelteKit', use: 'Web interface', license: 'MIT', url: 'https://github.com/sveltejs/kit/blob/main/LICENSE' },
			{ name: 'aiohttp', use: 'Web server', license: 'Apache-2.0 and MIT', url: 'https://github.com/aio-libs/aiohttp/blob/master/LICENSE.txt' },
			{ name: 'PyNaCl', use: 'Encrypted secrets', license: 'Apache-2.0', url: 'https://github.com/pyca/pynacl/blob/1.6.2/LICENSE' },
			{ name: 'libsodium', use: 'Encrypted secrets, part of PyNaCl', license: 'ISC', url: 'https://github.com/jedisct1/libsodium/blob/master/LICENSE' },
			{ name: 'CFFI', use: 'Encrypted secrets', license: 'MIT', url: 'https://github.com/python-cffi/cffi/blob/main/LICENSE' },
			{ name: 'pycparser', use: 'Encrypted secrets', license: 'BSD-3-Clause', url: 'https://github.com/eliben/pycparser/blob/main/LICENSE' }
		]
	},
	{
		title: 'Runtime and containers',
		items: [
			{ name: 'CPython', use: 'loaf itself and most services', license: 'PSF-2.0', url: 'https://github.com/python/cpython/blob/v3.13.18/LICENSE' },
			{ name: 'Python Build Standalone', use: 'Standalone loaf executable', license: 'MPL-2.0, LGPL-3.0 and others', url: 'https://www.mozilla.org/en-US/MPL/2.0/', review: 'Keep source and notice conditions when redistributing.' },
			{ name: 'Berkeley DB', use: 'Part of the standalone runtime', license: 'Sleepycat', url: 'https://github.com/astral-sh/python-build-standalone/blob/20261110/LICENSE.bdb.txt', review: 'Source access terms apply when redistributing.' },
			{ name: 'pip', use: 'Package installation', license: 'MIT', url: 'https://github.com/pypa/pip/blob/main/LICENSE.txt' },
			{ name: 'setuptools', use: 'Package build', license: 'MIT', url: 'https://github.com/pypa/setuptools/blob/main/LICENSE' },
			{ name: 'uv', use: 'Python MCP tools', license: 'Apache-2.0 or MIT', url: 'https://github.com/astral-sh/uv#license' },
			{ name: 'Node.js', use: 'JavaScript MCP tools, interface build', license: 'MIT', url: 'https://github.com/nodejs/node/blob/main/LICENSE' },
			{ name: 'Docker Compose', use: 'Starting the services', license: 'Apache-2.0', url: 'https://github.com/docker/compose/blob/main/LICENSE' },
			{ name: 'Docker Buildx', use: 'Building the images', license: 'Apache-2.0', url: 'https://github.com/docker/buildx/blob/master/LICENSE' },
			{ name: 'Debian packages', use: 'Base of the images', license: 'Various', url: 'https://www.debian.org/legal/licenses/', review: 'Each package has its own notice in /usr/share/doc.' }
		]
	},
	{
		title: 'Default and example models',
		note: 'A model that you download yourself has the license named on its Hugging Face page.',
		items: [
			{ name: 'Granite 4.0 H 350M', use: 'Default chat model', license: 'Apache-2.0', url: 'https://huggingface.co/ibm-granite/granite-4.0-h-350m' },
			{ name: 'Qwen2.5 0.5B Instruct', use: 'Default research model', license: 'Apache-2.0', url: 'https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct/blob/7ae557604adf67be50417f59c2c2f167def9a775/LICENSE' },
			{ name: 'Qwen3 4B and 14B', use: 'Example', license: 'Apache-2.0', url: 'https://huggingface.co/Qwen/Qwen3-4B-GGUF/blob/main/LICENSE' },
			{ name: 'Qwen2.5-Coder 7B and 14B', use: 'Example', license: 'Apache-2.0', url: 'https://huggingface.co/Qwen/Qwen2.5-Coder-7B-Instruct-GGUF/blob/main/LICENSE' },
			{ name: 'Ministral 3 3B Reasoning', use: 'Example', license: 'Apache-2.0', url: 'https://huggingface.co/mistralai/Ministral-3-3B-Reasoning-2512-GGUF' },
			{ name: 'SmolLM2 135M Instruct', use: 'Release tests', license: 'Apache-2.0', url: 'https://huggingface.co/HuggingFaceTB/SmolLM2-135M-Instruct' }
		]
	}
];
