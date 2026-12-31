"""MS-SWIFT's command line arguments as a token list: read them and set one, without an argument parser that would
have to know every MS-SWIFT option."""


def parse(argv: list[str]) -> dict:
    """`{name: value or list}` of `--name value...` tokens; a value that starts with `-` but is a number stays a value."""
    out, key = {}, None
    for token in argv:
        if token.startswith("--") and len(token) > 2 and not _number(token):
            key = token[2:].replace("-", "_")
            out[key] = []
        elif key is not None:
            out[key].append(token)
    return {k: (v[0] if len(v) == 1 else v) for k, v in out.items()}


def _number(token: str) -> bool:
    try:
        float(token)
        return True
    except ValueError:
        return False


def set_arg(argv: list[str], name: str, values) -> list[str]:
    """The token list with `--name` set to `values` (a string or a list), replacing every earlier occurrence."""
    values = values if isinstance(values, list) else [values]
    out, skip = [], False
    for token in argv:
        if token.startswith("--") and len(token) > 2 and not _number(token):
            skip = token[2:].replace("-", "_") == name
        if not skip:
            out.append(token)
    return out + [f"--{name}", *[str(v) for v in values]]


def as_list(value) -> list:
    return [] if value is None else value if isinstance(value, list) else [value]
