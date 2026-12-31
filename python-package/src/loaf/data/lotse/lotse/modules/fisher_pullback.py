"""M5 fisher-pullback: pull the trained change back where the reference text is sensitive, in closed form."""

ID = "fisher-pullback"


def finish(step):
    from .. import checkpoints, post, statistics
    settings = step.plan["modules"][ID]
    factors, _ = statistics.load(step.plan["statistics_file"])
    if checkpoints.is_adapter(step.folder):
        return post.pullback_adapter(step.folder, factors, settings["keep"])
    form = "diagonal" if settings["form"] == "auto" else settings["form"]
    return post.pullback_full(step.folder, step.plan["model"], factors, settings["keep"], form)
