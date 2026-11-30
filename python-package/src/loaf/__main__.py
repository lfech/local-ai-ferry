# __main__.py - Interpreter-based entry point, equivalent to the loaf command.
# Used by copyable follow-up commands so they retain the current virtualenv.

# --- Delegate to the same callable registered as the console script ---
from .cli import main
from . import assets

if __name__ == "__main__":
    debian = assets.DATA_DIR == assets.SYSTEM_PACKAGE_MARKER.parent or assets.debian_package()
    raise SystemExit(main(verify_code="debian" if debian else None))
