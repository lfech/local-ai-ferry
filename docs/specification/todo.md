# ToDo list for development

## Core functionality

1. Enable Open Terminal as the default terminal on all models who support it by default.
2. Write a proposal on a fully featured yet small Open Source and free Web Search engine for the Open WebUI. First research what search
providers are available that do not require an api key and are commercially at least internally completely usable for free.
I want compatibility with the open-webui:main-slim image - the latter sadly excludes ddgs.
Probably we need to set up an additional optional service that is to be enablable via configuration.
Evaluate the steps to integrate that container into the normal online offline transfer workflow of loaf. This Web Search engine shall
be the default engine for OpenWebUI and all models shall be enabled Web Search capability if the feature is enabled in loaf config.
3. Think again how to inject the settings for open-webui, if it was not done on a per run basis before. Some settings may change on a
run by run basis, so they shall be updated according to the loaf settings.
5. Evaluate which functions, features and skills are to be enabled for all models and which permissive defaults to set.

The active list is empty. [Development record](../records/development.md)
