"""M4 graft: add the change learned on a base model, scaled, to its post-trained sibling; written next to the final
checkpoint as `graft-<step>`."""

import os

ID = "graft"


def finish(step):
    from .. import post
    settings = step.plan["modules"][ID]
    out = os.path.join(step.output, f"graft-{step.checkpoint_step()}")
    return post.graft(step.folder, step.plan["model"], settings["target"], out, settings["scale"])
