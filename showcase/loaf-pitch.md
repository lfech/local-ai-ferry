# **Local AI Ferry (LoAF)**

**A portable, self-hosted AI environment for offline systems.**
Download, data preparation, continued training, release to chat and chat in a multi-user and -tool framework.

LoAF prepares a complete local AI deployment on a connected Debian machine and transfers it to an offline or air-gapped system.

The goal is to make local LLM inference, chat and model fine-tuning manageable without requiring users to build and maintain the entire infrastructure themselves.

## **What it does**

- **Deployment:** Sets up Docker-based services, Ollama and Open WebUI. Supports NVIDIA GPU and CPU inference.
- **Chat:** Provides a local multi-user chat interface, with optional per-chat terminal containers, MCP tools, web search and telemetry.
- **Data preparation:** Converts documents, source code and other project files into training corpora. Scans for leaked secrets, filters and deduplicates content. Can generate SFT training examples using a local teacher model.
- **Training:** Provides a web-based workflow through its web UI Luntu, using MS-SWIFT for continued pre-training and supervised fine-tuning. Preference optimization methods are also supported.
- **Evaluation and release:** Evaluates checkpoints, exports them as Ollama-compatible models and makes them available in Open WebUI. Checkpoints and releases retain their provenance.
- **Offline transfer:** Packages models, container images, configuration, datasets and other deployment data into a portable archive. SHA-256 checksums allow verification before importing it on the target machine.

Training and model conversion use isolated containers. Data preparation and export workers run without network access. Chat history is not automatically used for training.

## **Development priorities**

The current priority is to stabilize the existing deployment, training and transfer workflows, improve documentation and make the system easier to operate.

Longer term, I want to explore controlled model adaptation using approved team data, automated evaluation against verifiable tests and provide more up-to-date training and inference serving methods.

## **License**

LoAF is released under the BSD 3-Clause license and will remain free and open source.

## **Grant funding**

Funding would primarily support continued development and testing.

+ Better access to models that can excel in their work.
+ Current reduced usage limits of five hours per session are becoming a practical bottleneck for development. And for a currently hobby project I do not plan to spend 100 € / month.
+ Learn more about engineering with LLMs and coding agents.
+ Have a lot of fun.
+ Hopefully find a good contributor base and community.

**Prepare locally. Train locally. Export. Import. Run offline.**

Repository:\
https://github.com/lfech/local-ai-ferry

Video Demo:\
https://www.youtube.com/watch?v=H-TDFJtJO5g