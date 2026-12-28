"""Resolve ordered command-line selections against a command's defaults."""


class Selection:
    # Parse words into add/remove operations, rejecting unknown or repeated names.
    def __init__(self, words, parts, *, label, aliases=(), unknown=None):
        self.parts = parts
        self.operations = []
        seen = set()

        for word in words:
            # A leading "-" removes and "+" adds; plain words default to adding.
            add = not word.startswith("-")
            name = word[1:] if word.startswith(("+", "-")) else word
            if name not in parts and name not in aliases:
                if unknown:
                    raise ValueError(unknown.format(name=name))
                raise ValueError(f"invalid {label}. Use {', '.join((*aliases, *parts))}.")
            operation = (add, name)

            # The same name may appear once per operation, not twice.
            if operation in seen:
                raise ValueError(f"Specify each {label} once per operation.")
            seen.add(operation)
            self.operations.append(operation)

    # Apply the operations to the defaults and return the order-preserving result.
    def resolve(self, defaults, *, aliases=None, available=None, requires=None):
        aliases = aliases or {}
        requires = requires or {}

        # With no operations, all defaults stay; a leading removal starts from them; a leading addition starts from nothing.
        selected = set(defaults) if not self.operations or not self.operations[0][0] else set()
        for add, name in self.operations:
            affected = set(aliases[name] if name in aliases else (name,))
            if add:
                if available is not None and name in aliases:
                    affected.intersection_update(available)
                selected.update(affected)
                for part in affected:
                    selected.update(requires.get(part, ()))
            else:
                selected.difference_update(affected)

                # Removing a part also removes the parts that depend on it.
                for part, dependencies in requires.items():
                    if affected.intersection(dependencies):
                        selected.discard(part)

        return tuple(part for part in self.parts if part in selected)
