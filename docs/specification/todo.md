# ToDo list for development

## Core functionality

1. Make the "loaf setup" command install all parts by default and similar to "loaf backup" I can select or deselect some parts. Make it do that in the path-appropriate and compatible way for each of the three installation types. parts: venv, launcher wheel, python requirements, Editable launcher, NVIDIA CTK debian installation, terminal server key.
Update documentation. Make sure the backup carries all date to the offline site and that loaf setup can use all applicable parts (e.g. not the project venv but only the testing venv in /var/lib/loaf/).
2. Check what permissive settings can be enabled in openwebui to make the models as agent-capable as possible if the models support it. Write a proposal for that.
3. Check the AMD ROCDXG support proposal in `docs/proposals/amd-gpu-support.md` and implement it in a small-step iterative develop-test approach. Do it in a tmp directory. Do some verification each 5 or 6 iterations. Before starting, develop a development and test strategy because this PC has an onboard Intel HD Graphics 630 only, so some emulation or mockup-testing or
fake it and verify might be necessary. Evaluate how much effort AMDgpu and Vulkan would be to implement, some numbers in SLOCs approx. for both separately.

[Development record](../records/development.md)
