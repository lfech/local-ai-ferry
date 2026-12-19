"""Clean the merged corpus with Data-Juicer (RUI-15): `clean_datajuicer.py RECIPE IN.jsonl OUT.jsonl STEPS.json`.

Runs in the Data-Juicer environment of the image, offline. The operators of the recipe run one after the other, so the
rows that each one removed are counted. The order of the rows stays that of the input.
"""

import json
import sys

import yaml


def main(recipe_path: str, source: str, target: str, steps_path: str) -> None:
    from data_juicer.core.data import NestedDataset
    from data_juicer.ops import load_ops

    with open(recipe_path, encoding="utf-8") as stream:
        process = yaml.safe_load(stream)["process"]
    with open(source, encoding="utf-8") as stream:
        rows = [json.loads(line) for line in stream if line.strip()]
    dataset = NestedDataset.from_list(rows)
    steps = []
    for entry in process:
        before = len(dataset)
        (name, parameters), = entry.items()
        operators = load_ops([{name: parameters or {}}])
        dataset = dataset.process(operators)
        steps.append({"op": name, "before": before, "after": len(dataset)})
        print(f"{name}: {before} -> {len(dataset)} rows", flush=True)
    with open(target, "w", encoding="utf-8") as stream:
        for item in dataset:
            stream.write(json.dumps({key: item[key] for key in ("text", "path", "sha256", "type", "source")},
                                    ensure_ascii=False) + "\n")
    with open(steps_path, "w", encoding="utf-8") as stream:
        json.dump(steps, stream)


if __name__ == "__main__":
    main(*sys.argv[1:5])
