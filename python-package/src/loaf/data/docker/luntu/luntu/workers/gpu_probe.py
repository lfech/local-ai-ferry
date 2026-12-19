"""Print `[{index, name, total_mib, free_mib, utilization}]` of the GPUs that the container sees, with torch of the worker image."""

import json
import subprocess

import torch


def utilization():
    try:
        done = subprocess.run(["nvidia-smi", "--query-gpu=utilization.gpu", "--format=csv,noheader,nounits"],
                              capture_output=True, text=True, timeout=10)
        if done.returncode:
            return []
        return [int(line.strip()) for line in done.stdout.splitlines() if line.strip().isdigit()]
    except (OSError, ValueError, subprocess.SubprocessError):
        return []


percents = utilization()
print(json.dumps([{"index": index, "name": torch.cuda.get_device_name(index),
                   "total_mib": torch.cuda.mem_get_info(index)[1] >> 20,
                   "free_mib": torch.cuda.mem_get_info(index)[0] >> 20,
                   "utilization": percents[index] if index < len(percents) else None}
                  for index in range(torch.cuda.device_count())]))
