"""M2 head-epsilon: a higher Adam epsilon for the output projection only."""

from ..runtime import Module, unwrap

ID = "head-epsilon"


class Runtime(Module):
    """A higher Adam epsilon for the output projection only (arXiv 2610.09835); with tied embeddings that is the
    shared table, which is the same parameter."""

    def setup_optimizer(self, model, optimizer):
        output = unwrap(model).get_output_embeddings()
        head = {id(p) for p in (output.parameters() if output is not None else []) if p.requires_grad}
        if not head:
            raise RuntimeError("head-epsilon: the output projection does not train in this run")
        groups = []
        for group in optimizer.param_groups:
            own = [p for p in group["params"] if id(p) in head]
            rest = [p for p in group["params"] if id(p) not in head]
            if rest:
                groups.append({**group, "params": rest})
            if own:
                groups.append({**group, "params": own, "eps": self.settings["epsilon"]})
        optimizer.param_groups.clear()
        for group in groups:
            optimizer.param_groups.append(group)
