"""M0 statistics: the reference statistics (Σ, G per linear layer) that the other modules read, measured once and
cached by model, reference text and settings."""

import os

ID = "statistics"


def prepare(step):
    from .. import statistics
    cache = step.plan["reference"]["cache"] or os.path.join(step.work, "cache")
    step.plan["statistics_file"] = statistics.ensure(step.plan["model"], step.plan["reference"]["dataset"],
                                                     step.plan["modules"][ID], cache, device=step.device,
                                                     max_length=step.plan["reference"]["max_length"], log=step.log)
