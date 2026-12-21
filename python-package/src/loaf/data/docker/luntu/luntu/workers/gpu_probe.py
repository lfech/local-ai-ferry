"""Print `[{index, name, total_mib, free_mib, utilization}]` of the GPUs that the container sees, with torch of the worker image."""

import json
import subprocess

import torch


def nvidia_rows():
    """NVML figures by lower-case UUID, because WSL torch.cuda.mem_get_info ignores other processes' VRAM."""
    try:
        done = subprocess.run(
            ["nvidia-smi", "--query-gpu=uuid,memory.total,memory.used,utilization.gpu", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=10)
        if done.returncode:
            return {}
        rows = {}
        for line in done.stdout.splitlines():
            parts = [part.strip() for part in line.split(",")]
            if len(parts) < 4 or not parts[0]:
                continue
            try:
                total = int(parts[1])
                used = int(parts[2])
                utilization = int(parts[3]) if parts[3].isdigit() else None
            except ValueError:
                continue
            uuid = parts[0].lower().removeprefix("gpu-")
            rows[uuid] = (total, used, utilization)
        return rows
    except (OSError, ValueError, subprocess.SubprocessError):
        return {}


rows = nvidia_rows()
cards = []
for index in range(torch.cuda.device_count()):
    props = torch.cuda.get_device_properties(index)
    uuid = str(getattr(props, "uuid", "")).lower().removeprefix("gpu-")
    figure = rows.get(uuid)
    if figure is not None:
        total_mib, used_mib, utilization = figure
        free_mib = max(0, total_mib - used_mib)
    else:
        free_bytes, total_bytes = torch.cuda.mem_get_info(index)
        total_mib, free_mib, utilization = total_bytes >> 20, free_bytes >> 20, None
    cards.append({"index": index, "name": torch.cuda.get_device_name(index),
                  "total_mib": total_mib, "free_mib": free_mib, "utilization": utilization})
print(json.dumps(cards))
