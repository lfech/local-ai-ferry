"""Print `[{index, name, total_mib, free_mib}]` of the GPUs that the container sees, with torch of the worker image."""

import json

import torch

print(json.dumps([{"index": index, "name": torch.cuda.get_device_name(index),
                   "total_mib": torch.cuda.mem_get_info(index)[1] >> 20,
                   "free_mib": torch.cuda.mem_get_info(index)[0] >> 20} for index in range(torch.cuda.device_count())]))
