# ToDo list for development

## Core functionality

+ Document all the external configuration item version dependent scripts, hooks, initialization behavior in issues under `dependencies.md`.
+ llm-research.md proposal

## Future functionality

- Add gateway-controlled vLLM prefix-cache salting for deployments that need cache reuse with
  per-user or per-tenant separation. Verify that callers cannot select another tenant’s cache scope.

[Development record](../records/development.md)
