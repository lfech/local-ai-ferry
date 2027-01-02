# Security

Report suspected vulnerabilities privately. In the GitHub repository's
**Security and quality** tab, use **Report a vulnerability** if available.
If private reporting is unavailable, ask the maintainers for a private channel
without including the vulnerability details in a public issue.
[GitHub private reporting guide](https://docs.github.com/en/code-security/how-tos/report-and-fix-vulnerabilities/report-privately)

Include the affected checkout revision, the commands or settings involved,
the potential impact, and a minimal reproduction using disposable data.
Remove credentials and private information before sharing logs or attachments.
For issues specific to upstream Open WebUI, Ollama or Docker, use the relevant
upstream project's reporting channel.

The [threat model](docs/loaf/threat-model.md) names what a deployment protects, the risks that
remain and what the owner of the host must do.

Exports may include chats, settings, workspaces and credentials. Treat them
as private and keep them out of version control; the default `exports/` folder is ignored by Git.
A model export (`loaf model export`) holds model files only and is owner-only.
[Export contents and handling](docs/loaf/transfer.md#debian-export)
