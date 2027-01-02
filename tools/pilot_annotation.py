"""Interactive offline pilot annotation. Saves each answer before advancing."""
import argparse
import json
import time
from pathlib import Path
from tempfile import NamedTemporaryFile

from tools.annotation_preflight import check, read, validate

FILES = ("paper-labels.json", "reference-labels.json")


def prepare(corpus, questions, batch, folder, reviewer):
    check(corpus, questions, batch, None)
    if not reviewer.strip():
        raise ValueError("Reviewer required.")
    folder.mkdir(parents=True, exist_ok=False)
    for name in FILES:
        sheet = read(batch / name)
        sheet["reviewer"] = reviewer.strip()
        (folder / name).write_text(json.dumps(sheet, ensure_ascii=False, indent=2), encoding="utf8")


def annotate(corpus, questions, batch, folder, number, ask=input):
    check(corpus, questions, batch, None)
    papers, evidence = sheets = [read(folder / name) for name in FILES]
    if len({validate(read(batch / name), sheet) for name, sheet in zip(FILES, sheets)}) != 1:
        raise ValueError("Reviewer identity differs between sheets.")
    if not 1 <= number <= len(evidence["cases"]):
        raise ValueError("Invalid question number.")
    case = evidence["cases"][number - 1]["case"]
    print(f"审核人 {papers['reviewer']} · 第 {number} 题", case["question"])
    for question in case["subquestions"]:
        print("-", question)
    for name, sheet in zip(FILES, sheets):
        path = folder / name
        votes = sheet["cases"][number - 1]["relevant"]
        for index, key in enumerate(votes, 1):
            if votes[key] is not None:
                continue
            quote = evidence["evidence"][key] if sheet is evidence else None
            source = papers["sources"][quote["source_id"] if quote else key]
            print(f"\n{index}/{len(votes)}", source["title"], source["uri"])
            if quote:
                print(f"第 {quote['page']} 页", quote["quote"])
            start = time.monotonic()
            while True:
                answer = ask("y 相关 / n 不相关 / ? 待复核 / q 暂停，可在选项后加空格写备注 > ").strip()
                choice, _, note = answer.partition(" ")
                if choice in ("y", "n", "?", "q"):
                    break
            if choice == "q":
                return
            event = dict(question=number, sheet=name, item=key, note=note,
                         seconds=round(time.monotonic() - start, 2), choice=choice)
            with (folder / "notes.jsonl").open("a", encoding="utf8") as log:
                log.write(json.dumps(event, ensure_ascii=False) + "\n")
            if choice != "?":
                votes[key] = choice == "y"
                with NamedTemporaryFile("w", dir=folder, delete=False, encoding="utf8") as out:
                    temp = Path(out.name)
                    json.dump(sheet, out, ensure_ascii=False, indent=2)
                temp.replace(path)
    pending = sum(v is None for s in sheets for v in s["cases"][number - 1]["relevant"].values())
    print(f"本题剩余 {pending} 项待复核。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("corpus", "questions", "batch", "folder"):
        parser.add_argument(arg, type=Path)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--prepare", metavar="REVIEWER")
    group.add_argument("--question", type=int)
    args = parser.parse_args()
    paths = args.corpus, args.questions, args.batch, args.folder
    try:
        if args.prepare is not None:
            prepare(*paths, args.prepare)
        else:
            annotate(*paths, args.question)
    except (EOFError, KeyboardInterrupt):
        print("已暂停。")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.exit(1, f"Annotation failed: {exc}\n")
