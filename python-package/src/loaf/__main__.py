# __main__.py - Interpreter-based entry point, equivalent to the loaf command.
# Used by copyable follow-up commands so they retain the current virtualenv.

# --- Delegate to the same callable registered as the console script ---
from .cli import main
from . import assets

if __name__ == "__main__":
    # Treat the run as Debian when the data sits next to the system package marker.
    debian = assets.DATA_DIR == assets.SYSTEM_PACKAGE_MARKER.parent or assets.debian_package()

    # Hand the signing channel to the CLI so verification matches this installation.
    raise SystemExit(main(verify_code="debian" if debian else None))
