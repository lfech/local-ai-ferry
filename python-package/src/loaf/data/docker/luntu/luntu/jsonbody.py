"""Request bodies as strict JSON: the constants `NaN`, `Infinity` and `-Infinity`, which Python's parser takes, are
refused, so no non-finite number reaches a job or a setting. Shared by Luntu's app and its runner."""

import json


NON_FINITE = "the body is not JSON: NaN, Infinity and -Infinity are no JSON numbers"


def refuse_constant(name: str):
    raise ValueError(NON_FINITE)


def loads(text: str):
    """The parsed JSON text; `ValueError` with a reason for text that is no JSON or holds a non-finite constant."""
    try:
        return json.loads(text, parse_constant=refuse_constant)
    except ValueError as error:
        # The decoder's own message names a position in the body; the caller answers with one short reason.
        raise ValueError(NON_FINITE if str(error) == NON_FINITE else "the body is not JSON") from None


async def read(request):
    """The parsed body of an aiohttp request, as `loads` reads it."""
    return loads(await request.text())
