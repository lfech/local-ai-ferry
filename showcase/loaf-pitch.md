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

## **What is new in 0.18.0** (built, in final testing)

- **Lotse in Luntu:** training modules switched on per run, backend chosen per step, with the model sizes each module's evidence covers.
- **Measured, not promised:** every method ran against a plain baseline with seeds and controls. Replay and input projection cut forgetting; seven methods that did not hold up were removed.
- **About 19 % faster training steps** by default on supported models, with the same maths.
- **1,658 baseline tests in about a minute;** the slowest end-to-end checks went from 86 minutes to about 5.

## **Next milestones, and why they need tokens**

![LoAF milestones from v0.18.0: every milestone runs the same loop of research, proposal, approval, build, verify and release](loaf-milestones.png)

The GPU work runs locally and costs nothing but electricity. The real cost is agent time: reading research, designing, writing code, testing and checking it with a stronger model.

1. **Knowledge you can measure, on your own data.** An honest finding first: on our test corpus, fine-tuning taught the answer *format*, not the facts, and retrieval wins clearly for new facts. This milestone measures real fact learning on a real corpus, always against retrieval, and tests what research expects to help: many more exposures, varied restatements, and questions written by your own local model. About 15 agent work packages and 35–37 local GPU hours.
2. **A built-in knowledge base.** A local knowledge server with keyword and embedding search, connected to Open WebUI and backed up with the deployment. A helper suggests which documents belong in training and which in the knowledge base; you confirm each one. About 11 work packages, roughly 20 agent-days as planned.

All estimates. With five-hour usage windows, that is weeks of stop-and-go instead of days of steady work.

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