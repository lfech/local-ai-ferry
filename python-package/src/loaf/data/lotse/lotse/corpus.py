"""A synthetic engineering knowledge base for the experiments: fictional components with facts that no model knows,
written like internal documentation.

    python -m lotse.corpus OUT --entities 1500 --seed 0

writes `train.jsonl` (three documents per component: a datasheet, a service note and a catalogue entry, each stating
every fact in its own phrasing among general engineering prose), `sft.jsonl` (questions and answers on the same
facts), `heldout.jsonl` (questions in a phrasing that no training row uses, shuffled, so that any first N rows
cover many components) and `cloze.jsonl` (each fact as the completion of an unfinished sentence in yet another
phrasing, for continued pre-training, which learns text, not questions). Deterministic for a seed, so every arm of an experiment reads the same text.
"""

import json
import os
import random
import sys

SYLLABLES = "ka lo mi tren vor zu pel dax qui ron sal bek tor fin gal hux mer sib ost lan".split()
KINDS = ["valve", "relay", "pump", "sensor", "controller", "gearbox", "filter", "transceiver", "actuator", "regulator"]
MATERIALS = ["titanium", "bronze", "ceramic", "carbon fibre", "nickel alloy", "polymer", "cast iron", "aluminium"]
SITES = ["Arvik", "Bellhaven", "Corrin", "Dunmore", "Eskel", "Farrow", "Galt", "Hollin", "Istra", "Jorvale"]
TEAMS = ["the Delta group", "the Harbor team", "the North lab", "the Quarry group", "the Lantern team"]
CONNECTORS = ["M8", "M12", "DIN rail", "SMA", "terminal block", "USB-C"]

# (attribute, value, three phrasings: datasheet, service note, catalogue, held-out question)
ATTRIBUTES = [
    ("voltage", lambda r, _o: f"{r.choice([3.3, 5, 12, 24, 48])} volts",
     ["Supply voltage: {v}.", "Before servicing {n}, remember that it runs at {v}.",
      "{n} needs {v} to operate."],
     "What voltage does {n} need?"),
    ("material", lambda r, _o: r.choice(MATERIALS),
     ["Housing material: {v}.", "The housing of {n} is {v}, so clean it accordingly.",
      "{n} is built from {v}."],
     "What is the housing of {n} made of?"),
    ("site", lambda r, _o: r.choice(SITES),
     ["Manufactured in {v}.", "Replacement units of {n} ship from the plant at {v}.",
      "{n} is produced in {v}."],
     "Where is {n} produced?"),
    ("limit", lambda r, _o: f"{r.randint(2, 99)} bar",
     ["Pressure limit: {v}.", "{n} releases pressure above {v}; check the seal if it does so earlier.",
      "{n} opens at {v}."],
     "At what pressure does {n} open?"),
    ("year", lambda r, _o: str(r.randint(1987, 2023)),
     ["Introduced: {v}.", "Units of {n} older than the {v} release lack the service port.",
      "{n} has been on the market since {v}."],
     "In which year was {n} introduced?"),
    ("team", lambda r, _o: r.choice(TEAMS),
     ["Design owner: {v}.", "Questions about {n} go to {v}, who designed it.",
      "{n} was designed by {v}."],
     "Who designed {n}?"),
    ("connector", lambda r, _o: r.choice(CONNECTORS),
     ["Connector: {v}.", "{n} attaches through a {v} connector; do not force it.",
      "{n} uses a {v} connector."],
     "Which connector does {n} use?"),
    ("partner", lambda r, others: r.choice(others) if others else "no other unit",
     ["Paired unit: {v}.", "{n} is usually installed together with {v}.",
      "{n} works best with {v}."],
     "Which unit is {n} usually installed with?"),
]

# A fifth phrasing of every fact, as an unfinished sentence that no training row uses: the completion test of continued
# pre-training, which asks for the fact without asking a question.
CLOZE = {
    "voltage": "To power {n}, connect a supply of",
    "material": "The casing of {n} is made of",
    "site": "{n} is assembled in the town of",
    "limit": "The relief pressure of {n} is",
    "year": "{n} first went on sale in",
    "team": "The engineers responsible for {n} are",
    "connector": "{n} plugs in with a connector of type",
    "partner": "In most installations, {n} sits next to",
}

FILLER = [
    "Inspect the seals every six months.", "Keep the unit away from standing water.",
    "Torque the mounting screws evenly.", "Log every replacement in the maintenance book.",
    "Allow the unit to cool down before opening the cover.", "Use only approved spare parts.",
    "A short self-test runs after power-up.", "The status light blinks while the unit calibrates.",
    "Vibration shortens the life of the bearings.", "Label both ends of every cable.",
    "Check the earth connection after transport.", "Dust on the vents raises the operating temperature.",
]
HEADINGS = ["Datasheet", "Service note", "Catalogue entry"]


def name(rng: random.Random) -> str:
    return "".join(rng.choice(SYLLABLES) for _ in range(3)).capitalize() + "-" + str(rng.randint(10, 99))


def document(variant: int, n: str, kind: str, facts: list, rng: random.Random) -> str:
    sentences = [p[variant].format(n=n, v=v) for _a, v, p, _q in facts]
    rng.shuffle(sentences)
    for _ in range(2):
        sentences.insert(rng.randint(0, len(sentences)), rng.choice(FILLER))
    opening = [f"{HEADINGS[variant]}: {n}, a {kind}.", f"Service note for the {kind} {n}.",
               f"{n} is a {kind} in our catalogue."][variant]
    return " ".join([opening] + sentences)


def build(entities: int, seed: int) -> tuple[list[dict], list[dict], list[dict], list[dict]]:
    """`(train, sft, heldout, cloze)`; the cloze rows are shuffled with their own generator, so that they do not change
    the other files of a seed."""
    rng = random.Random(seed)
    names, used = [], set()
    while len(names) < entities:
        n = name(rng)
        if n not in used:
            used.add(n)
            names.append(n)
    train, sft, heldout, cloze = [], [], [], []
    for index, n in enumerate(names):
        kind = rng.choice(KINDS)
        others = names[:index] + names[index + 1:]
        facts = [(a, value(rng, others), phrasings, question) for a, value, phrasings, question in ATTRIBUTES]
        for variant in range(3):
            train.append({"text": document(variant, n, kind, facts, rng)})
        for _a, v, _p, question in facts:
            sft.append({"messages": [{"role": "user", "content": question.format(n=n)},
                                     {"role": "assistant", "content": f"{v[0].upper()}{v[1:]}."}]})
            asked = question.format(n=n)
            heldout.append({"query": f"Tell me: {asked[0].lower()}{asked[1:]}", "response": v})
        for attribute, v, _p, _q in facts:
            cloze.append({"context": CLOZE[attribute].format(n=n), "continuation": f" {v}"})
    rng.shuffle(train)
    rng.shuffle(heldout)
    random.Random(seed + 1).shuffle(cloze)
    return train, sft, heldout, cloze


def write(folder: str, entities: int = 1500, seed: int = 0) -> dict:
    os.makedirs(folder, exist_ok=True)
    counts = {}
    for file_name, rows in zip(("train.jsonl", "sft.jsonl", "heldout.jsonl", "cloze.jsonl"), build(entities, seed)):
        with open(os.path.join(folder, file_name), "w", encoding="utf-8") as stream:
            for row in rows:
                stream.write(json.dumps(row, ensure_ascii=False) + "\n")
        counts[file_name] = len(rows)
    return counts


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(prog="python -m lotse.corpus")
    parser.add_argument("out")
    parser.add_argument("--entities", type=int, default=1500)
    parser.add_argument("--seed", type=int, default=0)
    args = parser.parse_args()
    print(json.dumps(write(args.out, args.entities, args.seed)))
    sys.exit(0)
