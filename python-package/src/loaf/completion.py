"""Bash completion for loaf, generated from the command tables so that it follows the CLI.

A local installation puts the script where bash-completion loads it on first use. The Debian package
installs the same script system-wide and removes it with the package.
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import shlex

from . import assets, docs, locks, resources, services, transfer


MARKER = "# loaf Bash completion"
SYSTEM_PATH = Path("/usr/share/bash-completion/completions/loaf")
BASH_COMPLETION = Path("/usr/share/bash-completion/bash_completion")
DIRECTORY_OPTIONS = ("--project-dir", "--config-dir", "--backup-dir", "--default-config-dir", "--repository-dir", "--to")
TOP = "."
SINGLE_ARGUMENT = ("docs",)


# Where the per-user completion script lives.
def user_path() -> Path:
    """The per-user directory that bash-completion searches before the system one."""
    configured = os.environ.get("BASH_COMPLETION_USER_DIR", "").split(":")[0]
    base = Path(configured) if configured else locks.data_home() / "bash-completion"

    return base / "completions/loaf"


# Derive positional words and options for every command from the CLI tables.
def words() -> tuple[dict[str, list[str]], dict[str, list[str]], dict[str, str | None]]:
    """Positional words and options per command, and each option value's kind: directory, file or none."""
    from . import cli

    # Positional completions per top-level command or subcommand.
    arguments = {
        TOP: list(cli.COMMAND_HELP),
        **{command: ["all", *cli.SETUP_PARTS] for command in cli.INSTALL_MODES},
        "package": list(cli.PACKAGE_TARGETS),
        "download": list(cli.DOWNLOAD_PARTS),
        "export": [*transfer.TYPES, *transfer.ALIASES], "import": [*transfer.TYPES, *transfer.ALIASES],
        "docs": [*docs.guides(), docs.MANUAL],
        "run": [cli.RUN_LAST, *cli.SERVING, *services.NAMES], "stop": list(services.NAMES), "restart": list(services.NAMES),
        **{command: list(services.IMAGE) for command in ("build", "upgrade")},
        "secrets": ["derive", "encrypt", "remove", "renew"],
        "docker rm": list(resources.SELECTABLE),
    }
    arguments["download mcpo"] = arguments["download"]

    parser = argparse.ArgumentParser(add_help=False)
    cli.add_options(parser)
    actions = [action for action in parser._actions if action.help != argparse.SUPPRESS]
    flags = {next(flag for flag in action.option_strings if flag.startswith("--")): action.option_strings
             for action in actions}

    order = list(flags)

    def option_words(selected):
        # The help lists a group's options in the order the parser defines them; completion follows it.
        return [flag for option in sorted(selected, key=order.index) for flag in flags[option]]

    options = {TOP: option_words((*cli.GLOBAL_OPTIONS, "--version"))}

    # Build option lists per command and derive a key for every subcommand too.
    for command, details in cli.COMMAND_HELP.items():
        common = [flag for flag in cli.GLOBAL_OPTIONS
                  if flag != "--project-dir" or command not in cli.PROJECTLESS_COMMANDS]
        options[command] = option_words(details.options) + option_words(common)
        subcommands = cli.SUBCOMMAND_HELP.get(command, {})
        if subcommands:
            arguments[command] = list(subcommands)
        for subcommand, sub in subcommands.items():
            options[f"{command} {subcommand}"] = option_words(sub.options) + option_words(common)

    download_model_flags = set(option_words(cli.DOWNLOAD_MODEL_OPTIONS))
    # Without the models part, download takes no model options; "download mcpo" stands for every such selection.
    options["download mcpo"] = [flag for flag in options["download"] if flag not in download_model_flags]
    options["export --verify"] = option_words(cli.TRANSFER_OPTIONS) + option_words(cli.GLOBAL_OPTIONS)

    # Classify option values so the script offers directories or files.
    values = {}
    for action in actions:
        if action.metavar:
            flag = action.option_strings[-1]
            values[flag] = "directory" if flag in DIRECTORY_OPTIONS else "file" if action.metavar == "PATH" else None
    return arguments, options, values


# Render the Bash completion script from the derived tables (DOC-1).
def script(*, system: bool = False) -> str:
    from . import cli

    arguments, options, values = words()

    if not system and assets.standalone_executable() is not None:
        options[TOP].append("--license")

    def table(name: str, entries: dict[str, list[str]]) -> str:
        rows = (f"        [{shlex.quote(key)}]={shlex.quote(' '.join(items))}" for key, items in entries.items())
        return f"    local -A {name}=(\n" + "\n".join(rows) + "\n    )"

    def flags(kind: str | None) -> str:
        return "|".join(flag for flag, value in values.items() if value == kind)

    removal = "It is removed with the Debian package." if system else "Remove it with: loaf completion remove"
    return f"""\
{MARKER}, generated by loaf {assets.release_version()}. {removal}
_loaf() {{
    local cur=${{COMP_WORDS[COMP_CWORD]}} prev= key={TOP}
    local word candidate i prefix= positional_only=0 verify_backup=0 sign=
    local line=${{COMP_LINE:0:COMP_POINT}}
    local -a used=() choices=()
{table("options", options)}
{table("arguments", arguments)}
    # Bash splits '=' into a separate word. Use the input to spot an empty --name= before another word.
    line=${{line#*"${{COMP_WORDS[0]}}"}}
    for ((i = 1; i < COMP_CWORD; i++)); do
        word=${{COMP_WORDS[i]}}
        line=${{line#*"$word"}}
        if (( ! positional_only )); then
            case $word in
                --) positional_only=1; continue ;;
                --verify) verify_backup=1; continue ;;
                {"|".join(values)})
                    if (( i + 1 < COMP_CWORD )) && [[ ${{COMP_WORDS[i+1]}} == = ]]; then
                        ((i++))
                        if [[ $line == "="[[:blank:]]* ]]; then
                            line=${{line#=}}
                            continue
                        fi
                        line=${{line#*=}}
                    fi
                    if (( i + 1 >= COMP_CWORD )); then
                        prev=$word
                        [[ $cur == = ]] && cur=
                        break
                    fi
                    ((i++))
                    line=${{line#*"${{COMP_WORDS[i]}}"}}
                    continue ;;
                --*|-?|-vv*|=) continue ;;
            esac
        fi
        if [[ $key == {TOP} ]]; then
            key=$word
        elif [[ " {' '.join(cli.SUBCOMMAND_HELP)} " == *" $key "* ]]; then
            key="$key $word"
        else
            used+=("$word")
        fi
    done
    COMPREPLY=()
    if (( ! positional_only )); then
        if [[ $cur == --*=* ]]; then
            prev=${{cur%%=*}}
            prefix=$prev=
            cur=${{cur#*=}}
        fi
        case $prev in
            {flags("directory")})
                compopt -o filenames
                mapfile -t COMPREPLY < <(compgen -d -- "$cur") ;;
            {flags("file")})
                compopt -o filenames
                mapfile -t COMPREPLY < <(compgen -f -- "$cur") ;;
            {flags(None)}) return ;;
        esac
        case $prev in
            {flags("directory")}|{flags("file")})
                COMPREPLY=("${{COMPREPLY[@]/#/$prefix}}")
                return ;;
        esac
        # Restore an unrecognized inline option so regular option matching sees its prefix.
        cur=$prefix$cur
    fi
    [[ -n ${{options[$key]+set}} ]] || key=${{key%% *}}
    [[ -n ${{options[$key]+set}} ]] || key={TOP}
    case $key in
        download)
            [[ -n ${{used[*]}} && " ${{used[*]}} " != *" models "* && " ${{used[*]}} " != *" +models "* \
               && " ${{used[*]}} " != *" -"* ]] && key="download mcpo" ;;
        export)
            (( verify_backup )) && key="export --verify" ;;
    esac
    case $key in
      {"|".join(shlex.quote(key) for key in (*cli.SELECTABLE_PARTS, "download mcpo"))})
        case $cur in
            +*|-[!-]*) sign=${{cur:0:1}} ;;
        esac ;;
    esac
    # Offer the candidates in the order of the help: subcommands, then the command's options, then global options.
    compopt -o nosort 2>/dev/null
    if [[ $cur != -* || $positional_only == 1 || -n $sign ]]; then
        if (( ! ${{#used[@]}} )) || [[ " {' '.join(SINGLE_ARGUMENT)} " != *" $key "* ]]; then
            read -r -a choices <<< "${{arguments[$key]-}}"
            for candidate in "${{choices[@]}}"; do
                if [[ $sign != - ]]; then
                    [[ " ${{used[*]}} " == *" $candidate "* || " ${{used[*]}} " == *" +$candidate "* ]] && continue
                else
                    [[ " ${{used[*]}} " == *" -$candidate "* ]] && continue
                fi
                candidate=$sign$candidate
                [[ $candidate == "$cur"* ]] && COMPREPLY+=("$candidate")
            done
            # A partial positional word or a +/- selection only completes against positional words.
            [[ ( -n $cur && $cur != -* ) || -n $sign ]] && return
        fi
    fi
    if (( ! positional_only )); then
        mapfile -t -O "${{#COMPREPLY[@]}}" COMPREPLY < <(compgen -W "${{options[$key]}}" -- "$cur")
    fi
}}
complete -F _loaf loaf
"""


# Whether loaf created this completion file, judged by its first line.
def owned(path: Path) -> bool:
    if path.is_symlink() or not path.is_file():
        return False

    with path.open(encoding="utf-8", errors="replace") as source:
        return source.readline().startswith(MARKER)


# Install the completion file for the current user.
def install() -> str:
    if assets.debian_package():
        return f"The loaf Debian package provides Bash completion in {SYSTEM_PATH}. Nothing to install."

    target = user_path()
    if (target.exists() or target.is_symlink()) and not owned(target):
        raise OSError(f"{target} exists and was not created by loaf. Remove it first.")

    target.parent.mkdir(parents=True, exist_ok=True)

    # Install atomically by writing beside the target, then renaming it into place.
    staging = target.with_name(f".{target.name}.tmp")
    staging.write_text(script(), encoding="utf-8")
    staging.replace(target)
    message = f"Installed Bash completion in {target}. Open a new shell to use it."
    if not BASH_COMPLETION.is_file():
        message += ("\nbash-completion is missing. Install the Debian package bash-completion, "
                    f"or load the file from ~/.bashrc:\n  source {shlex.quote(str(target))}")
    return message


# Remove a loaf-owned completion file.
def remove() -> str:
    target = user_path()
    if not (target.exists() or target.is_symlink()):
        message = f"No loaf Bash completion in {target}."
    elif not owned(target):
        raise OSError(f"{target} was not created by loaf. It stays in place.")
    else:
        target.unlink()
        message = f"Removed {target}. Open a new shell to stop completing loaf."
    if assets.debian_package():
        message += f"\nThe Debian package keeps {SYSTEM_PATH} until the package is removed."

    return message
