# ToDo list for development

## Core functionality

The current cycle's items are done.

[Development record](../records/development.md)


## Proposal "llm-research-todos.md" decisions
D1. Take the alternative with a coherent naming.
D2. The research backend should go up when "[research] enabled = true" and it should be inactive on normal startup, so it can be injected later.
D3. Do it in the existing ollama-offline and ollama-online.
D4. Research should use only the already downloaded ollama models. The research will just hook into the running ollama.
D5. Stop it with the backend.
D6. Make two volumes for research configuration and one for research runs and observations.
D7. As proposed, not the alternative.
D8. As proposed, not the alternative.
D9. Apply research hookings, config and patches and then reload the backend to enable research and use one copy of the models only. This is the goal. If the experiments can then be hot-plugged, this would be awesome, so the research can just run per default and later somebody can start research without restarting the backend.
D10. Make the reachability configurable.

You have allowance to update specification.

Maybe it is better to customize the ollama offline and online images with a research dispatcher that normally runs nothing, exposes a port and can be attached to or called by the research container to run experiments. Once "[research] enabled = true" this dispatcher would set it's hooks into the ollama runner and then be available to the just started research container to inject stuff.