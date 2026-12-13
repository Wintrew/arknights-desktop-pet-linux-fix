"""Collect representative individual scene evidence for operator cards, using PRTS only."""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import re

if __package__:
    from .sync_prts_sources import DEFAULT_DIR, Pages, clean, page_url, save
else:
    from sync_prts_sources import DEFAULT_DIR, Pages, clean, page_url, save

INDEX = ["干员剧情一览/" + r + "干员" for r in ("六星", "五星", "四星", "三星", "一二星")]
INFO = "情报处理室"
PHASE = {"行动前": "BEG", "行动后": "END", "幕间": "NBT"}


def event_info(text):
    """Read the stage before/after separately, preserving explicit link overrides."""
    summaries, collections = {}, set()
    anchor = ""
    for line in text.splitlines():
        if match := re.match(r"{{锚点\|([^{}|]+)}}", line):
            anchor = match[1]
        if match := re.match(r"{{剧情简介\|([^{}]+)}}", line):
            args = match[1].split("|")
            if len(args) < 4 or args[2] not in PHASE:
                continue
            code, title, phase, synopsis = (v.strip() for v in args[:4])
            named = dict(v.split("=", 1) for v in args[4:] if "=" in v)
            stage = named.get("链接", f"{code} {named.get('关卡名', title)}/{PHASE[phase]}")
            summaries[stage] = (anchor, clean(synopsis))
        if "剧情跳转" in line:
            collections.update(re.findall(r"\blink=([^{}|]+/NBT)", line))
    return summaries, collections


def appearances(pages, names):
    """Rows can group alternate forms. Exact speaker labels are checked separately."""
    by_role = defaultdict(lambda: defaultdict(list))
    for page in pages:
        text = re.sub(r"<!--.*?-->", "", page["text"], flags=re.S)
        for row in re.split(r"^\|-[ \t]*\r?\n", text, flags=re.M):
            columns = [line for line in row.splitlines() if line.startswith("|") and line != "|}"]
            if len(columns) < 3:
                continue
            roles = set(re.findall(r"{{干员头像/情报\|([^{}|]+)}}", columns[0])) & names
            for kind, column in zip(("主线", "活动"), columns[1:3]):
                links = re.findall(r"\[\[([^\[\]|#]+/(?:BEG|END|NBT))(?=[|\]])", column)
                for role in roles:
                    by_role[role][kind].extend(links)
    return by_role


def named_sentences(text, role):
    # Avoid assigning words such as 年、红、空、阿 to an operator just because they
    # appeared inside a common noun. These roles can still use their verified dialogue.
    if len(role) < 2:
        return []
    return [s for s in re.split(r"(?<=[。！？])", text) if role in s]


def speakers(text):
    lines = defaultdict(list)
    utterances = re.finditer(r'^[ \t]*\[name\s*=\s*"([^"]+)"\][ \t]*(.+)$', text, re.I | re.M)
    for turn, match in enumerate(utterances):
        speaker, line = match.groups()
        line = re.sub(r"{@nickname}", "博士", clean(line.strip()), flags=re.I)
        line = line.replace("{@nbs}", " ")
        if len(re.findall(r"[\u4e00-\u9fff]", line)) >= 6:
            lines[speaker].append((turn, line))
    return lines


def evidence(role, page, kind, synopsis, lines, info):
    dialogue = lines.get(role)
    if not dialogue:
        return None
    # Keep quotes close enough to describe one exchange and avoid combining the
    # beginning and ending of a long scene into a fictitious causal chain.
    index = min(range(len(dialogue)), key=lambda i: abs(len(dialogue[i][1]) - 52))
    center = dialogue[index][0]
    fragment = " / ".join(text[:140] for turn, text in dialogue[max(0, index-1):index+2]
                          if abs(turn-center) <= 5)
    group = re.search(r"\|剧情分组=([^\n|}]+)", page["text"])
    relevant = named_sentences(synopsis, role)
    material = (("梗概中点名：" + "".join(relevant) + "\n") if relevant else "")
    result = dict(title=(("《" + group[1] + "》") if group else "") + page["name"],
                  kind=kind, url=page_url(page["name"], page["revid"]), revid=page["revid"],
                  speaker=role, summary=material + role + "在本幕的原话摘选：" + fragment)
    if relevant:
        result["synopsis_url"] = page_url(info["name"], info["revid"])
    return result


def sync(root):
    names = set(json.loads((root / "roster.json").read_text(encoding="utf-8"))["operators"].values())
    out = root / "narrative"
    cache = Pages(out / "revisions")
    refs = cache.get([*INDEX, INFO])
    info = refs[INFO]
    summaries, collections = event_info(info["text"])
    indexed = appearances((refs[k] for k in INDEX), names)

    # Newer events can be indexed in the intelligence archive before the
    # appearance tables are updated. Still require that person's exact speech.
    for title, (_, synopsis) in summaries.items():
        for name in names:
            if named_sentences(synopsis, name):
                indexed[name]["活动"].append(title)

    # Select a few representative scenes per operator and kind before fetching
    # scripts. Prefer a synopsis about this operator and short story collections.
    queues = {}
    for role, kinds in indexed.items():
        for kind, titles in kinds.items():
            ordered = sorted(dict.fromkeys(titles), key=lambda t: (
                not bool(named_sentences(summaries.get(t, ("", ""))[1], role)), t not in collections))
            if ordered:
                queues[role, kind] = ordered[:6]
    result = defaultdict(list)
    fetched = {}
    for step in range(6):
        selected = {key: titles[step] for key, titles in queues.items() if len(titles) > step}
        need = set(selected.values()) - fetched.keys()
        print(f"pass {step + 1}: {len(selected)} operator/category pairs, {len(need)} additional scenes", flush=True)
        pages = cache.get(need)
        for title in need:
            page = pages.get(title)
            fetched[title] = (page, speakers(page["text"])) if page else (None, {})
        for (role, kind), title in selected.items():
            page, lines = fetched[title]
            if page and (entry := evidence(role, page, kind, summaries.get(title, ("", ""))[1], lines, info)):
                result[role].append(entry)
                del queues[role, kind]
    save(out / "operators.json", dict(sorted(result.items())))
    summary = {"operators": len(names), "with_evidence": len(result),
               "scene_pages_read": sum(page is not None for page, _ in fetched.values()),
               "side_story_synopses": len(summaries), "story_collection_links": len(collections),
               "evidence_by_kind": {k: sum(e["kind"] == k for items in result.values() for e in items)
                                    for k in ("主线", "活动")},
               "index_revisions": {k: v["revid"] for k, v in refs.items()}}
    save(out / "coverage.json", summary)
    print(json.dumps(summary, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=DEFAULT_DIR)
    sync(parser.parse_args().input)
