"""Give up root for the unprivileged service user, and prove that it cannot be regained."""

import os
import sys

USER_ID = GROUP_ID = 1000


def drop(module=os, uid: int = USER_ID, gid: int = GROUP_ID) -> bool:
    """Drop from root to uid:gid; False when the process was not root. Exits when root could be regained."""
    if module.geteuid() != 0:
        return False
    module.setgroups([])
    module.setgid(gid)
    module.setuid(uid)
    if (module.getuid(), module.geteuid(), module.getgid(), module.getegid()) != (uid, uid, gid, gid):
        sys.exit("luntu: the process could not drop root")
    try:
        module.setuid(0)
    except PermissionError:
        return True
    sys.exit("luntu: the process can still regain root")
