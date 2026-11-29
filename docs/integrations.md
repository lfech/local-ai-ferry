# Host integrations

[Project overview](../README.md)

[Integration commands](cli-help.md#integration) ·
[Open WebUI reverse proxy](open-webui.md#reverse-proxy-for-open-webui) ·
[Continue and Tether](open-webui.md#desktop-and-editor-integrations)

## systemd

Generate the system-wide unit using the installed `loaf` under the account
that will run the service. That account needs Docker access. The unit uses
the selected project, Python environment, override directory and namespace.
Like the Debian package's unit, it requires `docker.service` and starts after
it. `ExecStart` runs `loaf run offline --attach`, which follows logs in the
foreground after startup; generate it with `--cpu` for a host without NVIDIA
GPU access. For the Debian package's system deployment on such a host,
install the output of `/usr/bin/loaf --system integration systemd --cpu` as
`/etc/systemd/system/loaf.service`, which replaces the packaged unit. Stopping the unit runs `loaf stop` for the same
deployment and removes its service containers. Both units allow 90 seconds
for that, because the terminal server may take 45 seconds to stop its chat
containers.

```bash
loaf integration systemd > local-ai-ferry.service
systemd-analyze verify ./local-ai-ferry.service
sudo install -m 0644 local-ai-ferry.service /etc/systemd/system/local-ai-ferry.service
sudo systemctl daemon-reload
sudo systemctl enable --now local-ai-ferry.service
```

[Docker access](debian.md#docker-access) ·
[systemd service options](https://www.freedesktop.org/software/systemd/man/latest/systemd.service.html)
