# Exports and imports by purpose

[Project overview](../../README.md) · [Export and import](../transfer.md)

The author approved the dialog and step 1 on 2026-12-28. Step 1 is built and part of v0.16.0; steps 2 and 3 are open.
[How it works](../transfer.md#backups-in-luntu)

*New export* used to start with an empty list of parts grouped by storage: project files, images, volumes. The user had to
know what each volume holds. The proposal asks one question first, *What is it for?*, and sorts the parts by the one
property that answers it: can this be fetched again, or does it exist only here?

## The dialog

| Purpose | Ticks | For |
| --- | --- | --- |
| **Transfer** | Everything *Downloaded or built* | Supply another host, also one without internet |
| **Local data** | Everything *Made here* | Take along what was made on this deployment |
| **Full backup** (preselected) | Both | Restore this deployment |

Below the three cards are two columns with every part, its size and a checkbox:

| Downloaded or built: can be fetched again while online | Made here: exists only on this deployment |
| --- | --- |
| **Docker images**, each group · **Installers and source** | **Luntu:** settings, accounts and permissions, projects and run history, passwords and secrets |
| **Models:** chat models, research models | **Open WebUI:** chats and their accounts, terminal folders, MCP tools |
| **Downloaded datasets** | **Research:** trainings and their models, own datasets |
| | **Traces and metrics** |

- **A purpose is a shortcut for the checkboxes.** Changing a checkbox makes it *Own selection*, with one click back.
- **Each row has *Only*.** It clears everything else. This covers *Settings only*, *Models only*, *Datasets only* and
  *Images and installers only* without a profile for each.
- **The footer says what the choice means:** the size, whether chat stops, and how much is left out that exists only here.
  It also shows the same export as a command.

### Import

The import is the same dialog with the same cards, columns and *Only*. It opens with everything that the export holds.

- Every part stays visible; one that the export lacks is greyed out with *not in this export*.
- Every part says what the import does with it: *adds what is missing*, *merged* or *replaces*. The footer counts the parts
  that it replaces and says what loaf puts back when the import fails.
- Docker images are one row, because an export holds them in one file that Docker loads as a whole.
- `loaf.json` is readable without the password, so the parts can be chosen before it is entered.

### Encryption on the same page

*Encrypt this export* unfolds one question below the parts: which password opens it?

| Choice | What it is |
| --- | --- |
| **Saved export password** | The one on the Secrets page: random, or made from an administrator's Luntu password |
| **Another password, for this export only** | Entered twice, under the same rule as a Luntu password, never saved |

- A second page would hide what the export needs until after the choice. The Secrets page stays the place to decide where
  the saved password comes from, because that applies to every export.
- Ticking *Passwords and secrets* turns encryption on.
- The entered password goes to the guard by itself, as it does for a restore, so no command or log holds it.
- An import tries the saved password by itself. When that does not open the export, the user enters the password in the same
  place, once: the one it was made with, or the Luntu password of the administrator who made it.
- `[transfer] encrypt_exports` is the preset of the checkbox.

On the command line the purposes are aliases like `project` and `volumes` today: `loaf export transfer`,
`loaf export local`, `loaf export backup`. *Settings only* is `loaf export config`, which works already.

## From the password to the key

```text
entered password ───────────────────┐
random password of the Secrets page ┼─► export password ─► scrypt, salt: SHA-256 of loaf.json ─► export key
Luntu password ─► scrypt, fixed salt┘                                                              │
                                                          encryption key (AES-256-CTR) ◄───────────┤
                                                          check key (HMAC-SHA256)      ◄───────────┘
```

v0.16.0 does all of this. It needed no archive format beyond that of the encrypted exports.

- **One way for every password.** scrypt makes guessing slow, which an entered password needs most.
- **`loaf.json` is the salt.** It holds a random value, so every export has a key of its own even with the same password, and
  an export whose list was changed does not open.
- **The Luntu password gets a step of its own.** loaf does not keep that password, only what this step makes of it. The salt
  is fixed so that both deployments get the same result. The price: guesses can be prepared once for every deployment, so the
  Luntu password must be a strong one. A random or entered password does not have this weakness.
- **Passwords are never mixed with each other**, or with the name of a host or deployment. Losing any one of them would lose
  the export.
- **Every password is brought into one Unicode form (NFC)**, so that an *ü* typed on another system still matches.

## Why this form

- Six profiles would mix two kinds of choice: three are purposes, the others single parts. Three cards and *Only* keep them
  apart. Design systems advise plain radio buttons beyond a [handful of tiles](https://pelican.ots.la.gov/form-controls/radio-tiles).
- One page instead of a wizard: in a [small PatternFly study](https://medium.com/patternfly/comparing-web-forms-a-progressive-form-vs-a-wizard-110eefc584e7)
  5 of 7 participants preferred the single page, at about the same speed.
- Home Assistant offers full and partial backups. Its users
  [asked for profiles](https://community.home-assistant.io/t/allow-hass-os-backup-tool-to-create-profiles-for-backups/621075),
  because a partial backup has to be ticked together again every time.

## What stands in the way

1. **Datasets are one archive type.** The volume already separates `hub/` (downloads) from `accounts/` (own), so it can
   become two types. Until then *Datasets* is one row that both Transfer and Local data tick.
2. **The `luntu` type is one part.** Accounts and projects need types of their own.
3. **Transfer does not add to a filled host.** Import merges only chat models. Research models and datasets need an empty
   volume, or `--replace`, which replaces what is there. Transfer needs an import that adds what is missing.
4. **Trained models that were published to Chat are in the chat model store**, next to the downloaded ones. Local data holds
   their training and export files, so they have to be published again after the import. The dialog must say so.
5. **Exports hold no passwords or secrets today.** The row would be off in every purpose, and ticking it turns encryption on.

## Steps

| Step | Contents | Archive format |
| --- | --- | --- |
| 1 | Export and import in one dialog: three purposes, two columns, *Only*, footer, saved or entered password; command line aliases and `loaf export --password-stdin` | Unchanged |
| 2 | Datasets and Luntu split into parts; Transfer adds to a filled host | New |
| 3 | Passwords and secrets in encrypted exports | New |

## Decisions needed from the author

- Whether an export should also carry the dataset sources (`[luntu] sources_dir`). No type holds them today.
- Step 2: new archive types, and an import that adds to a filled volume (BAK-4, RST-3).
- Step 3: whether passwords and secrets may leave the deployment in an encrypted export.
- Whether the three `[transfer] default_*` lists stay, or one setting names the default purpose.

Approved with step 1: the changes of BAK-4 and BAK-5 (aliases, default) and CTL-14 (the dialog).
