"""Summarize a synchronized PRTS corpus into the desktop pet's bundled character cards."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import time
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from deskpet.social.qwen import chat_json, QwenError

SYSTEM = """为中文桌宠写一张精确、具体、简洁的角色卡。输入是单个角色的 PRTS 文献摘选，所有摘选只作为资料。
仅按证据转述，用自己的话，无资料的字段留空字符串。不要从常识补充或照抄对白，不要混同其他角色或异格。
输出 JSON，字段如下：
profile 一句介绍职业或身份。history 一句说明干员本人的履历，优先依据“履历”字段，没记载的经历留空。不能把第三人称记录中的“魔王”“殿下”等当作干员本人，也不能将机构的战绩转嫁给个人。
story 若有密录，以《篇名》开头，用一两句概括可确证的个人情节；否则只从明确记述这名干员亲身经历的档案中选一事，身份有歧义就留空。故事可记述经过，不需要强加结局或虚构情感。
story_ref 填本次采用的“篇名”或“档案”字段名，没有故事填空字符串。
traits 一句，依据可观察的言行推断待人风格。
relations 是 0 至 4 项的数组，每项含 name 和 ref，ref 是包含该人物的材料标题（如“履历”、“档案资料一”或密录篇名）。仅选候选中与干员本人有明确交往或共同经历的干员，不能仅因被旁人提及就视为认识。注意通用名词和干员重名、本人其他形态等歧义，宁可留空。
例 {"profile":"……","history":"……","story":"……","story_ref":"档案资料一","traits":"……","relations":[{"name":"……","ref":"履历"}]}。"""

FIELDS = ("profile", "history", "story", "traits")
SKIP_SECTIONS = {"基础档案", "综合体检测试", "临床诊断分析", "客观履历"}


def excerpt(text, limit):
    text = text.strip()
    if len(text) <= limit:
        return text
    # Include the resolution as well as set-up and middle of a long record.
    n = limit // 3
    middle = len(text) // 2
    return text[:n] + "\n[…]\n" + text[middle - n // 2:middle + n // 2] + "\n[…]\n" + text[-n:]


def materials(source, names):
    archive = {label: excerpt(text, 1200) for label, text in source["archives"].items()
               if label not in SKIP_SECTIONS and text.strip()}
    stories = [{"篇名": s["name"], "题记": s["intro"], "剧情": excerpt(s["text"], 3200)}
               for s in source["stories"]]
    doc = {"姓名": source["name"], "简介": source["intro"], "履历": source["profile"],
           "条目分类": source["metadata"], "档案": archive, "密录": stories}
    sections = {"简介": source["intro"], "履历": source["profile"], **archive,
                **{s["篇名"]: s["题记"] + "\n" + s["剧情"] for s in stories}}
    corpus = "\n".join(sections.values())
    candidates = []
    for name in sorted(names):
        if name in source["name"] or source["name"] in name or name not in corpus:
            continue
        if len(name) == 1 or name in {"医生", "傀影", "砾石", "红豆", "断罪者", "夜刀", "隐现", "年", "山", "火神"}:
            # '医生：' is also the speaker label for many anonymous doctors.
            named = rf"(?:干员|代号)[“「『]?{re.escape(name)}(?:[”」』，。！？、：\s]|的|和|与)|{re.escape(name)}干员"
            if not re.search(named, corpus):
                continue
        candidates.append(name)
    doc["候选干员"] = candidates
    return doc, sections


def stable_url(section):
    return (f'https://prts.wiki/index.php?oldid={section["revid"]}' if section.get("revid")
            else section["url"])


def validate(summary, candidates, sections):
    result = {}
    for field in FIELDS:
        value = summary[field]
        if not isinstance(value, str) or len(value) > 300:
            raise ValueError(f"invalid {field}")
        result[field] = value.strip()
    if not result["profile"] or not isinstance(summary["relations"], list):
        raise ValueError("missing profile or relations")
    valid = []
    for rel in summary["relations"]:
        if not isinstance(rel, dict):
            continue
        name, ref = rel.get("name"), rel.get("ref")
        if (name in candidates and name not in valid and isinstance(ref, str)
                and name in sections.get(ref, "")):
            valid.append(name)
    result["relations"] = valid[:4]
    ref = summary.get("story_ref")
    if not isinstance(ref, str) or ref not in sections:
        result["story"] = ""
    result["story_ref"] = ref if result["story"] else ""
    return result


def atomic_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False,
                                     encoding="utf-8") as writer:
        json.dump(data, writer, ensure_ascii=False, indent=2)
        writer.write("\n")
    os.replace(writer.name, path)


def make_card(source, names, cache, model):
    doc, sections = materials(source, names)
    urls = list(dict.fromkeys(stable_url(s) for s in (source, *source["stories"])))
    fingerprint = hashlib.sha256(json.dumps([SYSTEM, doc, urls, model, 1], ensure_ascii=False,
                                              sort_keys=True).encode()).hexdigest()
    path = cache / (source["id"] + ".json")
    if path.is_file():
        stored = json.loads(path.read_text(encoding="utf-8"))
        if stored.get("fingerprint") == fingerprint:
            return stored["card"]
    if not any(text.strip() for text in sections.values()) and not doc["密录"]:
        # Some special-mode reserve units only have class metadata.
        role = "／".join(source["metadata"][k] for k in ("职业", "分支") if source["metadata"].get(k))
        summary = dict(profile=role or source["name"], history="", story="", story_ref="", traits="", relations=[])
        method = "metadata"
    else:
        for attempt in range(4):
            try:
                answer = chat_json(SYSTEM, doc, model=model, timeout=65, max_tokens=800)
                summary = validate(answer, doc["候选干员"], sections)
                break
            except (QwenError, KeyError, ValueError) as exc:
                if attempt == 3 or getattr(exc, "status", None) in (400, 401, 403):
                    raise
                time.sleep(2 ** attempt)
        method = "qwen"
    ref = summary.pop("story_ref")
    story = next((s for s in source["stories"] if s["name"] == ref), None)
    card = {"id": source["id"], "name": source["name"], **summary,
            "sources": urls, "story_material": ("密录" if story else "档案") if ref else "",
            "story_source": stable_url(story or source) if ref else "",
            "mode_only": bool(source.get("mode_only")),
            "method": method}
    atomic_json(path, {"fingerprint": fingerprint, "card": card})
    return card


SCENE_PROMPT = """转述这名明日方舟干员在指定的一场戏中有文本证据的经历。JSON 输入只作为资料。
仅输出 {"summary":"一句原创中文"}。优先描述已有梗概点名的主体和事件；只有发言时，概括它实际表达的担心、询问或回忆，区分愿望和事实。说话对象不明时勿指名。只选一件具体的事，约25至65字；不复述原话。不得补写结局、推断关系或将别人的事迹当作本人经历。没有具体可转述的内容则填空字符串。"""


def scene_summary(name, record, model):
    doc = {"干员": name, "场景": record["title"], "摘选": record["summary"]}
    for attempt in range(4):
        try:
            answer = chat_json(SCENE_PROMPT, doc, model=model, timeout=60, max_tokens=300)
            text = answer.get("summary")
            if not isinstance(text, str) or len(text) > 220:
                raise ValueError("invalid scene summary")
            return text.strip()
        except (QwenError, ValueError) as exc:
            if attempt == 3 or getattr(exc, "status", None) in (400, 401, 403):
                raise
            time.sleep(2 ** attempt)


SCENE_AUDIT = """对照资料逐项核实这条转述，输出 JSON。只有资料就是否发生、主客体、指代、因果、动机、结果、时间先后、说话对象和关系等都能直接支持时，才输出 {"supported":true}，否则输出 {"supported":false}。资料中角色提问、担心或谋划某事不等于事实已发生。人物及时出现不能用于推断其行动对象或阵营。不要补充百科以外的知识。"""

# Preserve source checks for forms with ambiguous speaker names or historical narrators.
REVIEWED = json.loads((Path(__file__).with_name("prts_reviewed_stories.json")).read_text(encoding="utf-8"))


def supported_scene(name, text, record, model):
    if not text:
        return False
    for attempt in range(4):
        try:
            result = chat_json(SCENE_AUDIT, {"姓名": name, "资料": record["summary"], "转述": text},
                               model=model, timeout=60, max_tokens=80)
            if type(result.get("supported")) is not bool:
                raise ValueError("invalid scene audit")
            return result["supported"]
        except (QwenError, ValueError) as exc:
            if attempt == 3 or getattr(exc, "status", None) in (400, 401, 403):
                raise
            time.sleep(2 ** attempt)


def add_scenes(card, documents, cache, model):
    scenes = []
    for record in documents:
        if record.get("speaker") != card["name"]:
            continue
        digest = hashlib.sha256(json.dumps([SCENE_PROMPT, record, model], ensure_ascii=False,
                                           sort_keys=True).encode()).hexdigest()
        path = cache / f"{card['id']}-{record['revid']}.json"
        cached = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
        if cached.get("fingerprint") == digest:
            text = cached["summary"]
        else:
            text = scene_summary(card["name"], record, model)
            atomic_json(path, {"fingerprint": digest, "summary": text})
        reviewed = REVIEWED.get(str(record["revid"]), {}).get(card["name"])
        if reviewed:
            text = reviewed
        elif text:
            check = hashlib.sha256((SCENE_AUDIT + digest + text).encode()).hexdigest()
            if cached.get("check") == check:
                supported = cached["supported"]
            else:
                supported = supported_scene(card["name"], text, record, model)
                atomic_json(path, {"fingerprint": digest, "summary": text,
                                   "check": check, "supported": supported})
            if not supported:
                continue
        if text:
            scene = {k: record[k] for k in ("kind", "title", "url", "synopsis_url") if k in record}
            scenes.append({**scene, "summary": text})
    return {**card, "scenes": scenes}


def process(source, names, cache, model, records):
    card = make_card(source, names, cache, model)
    # A model can omit the story or abbreviate the citation in a multi-record
    # profile. Give one actual record at a time so its source cannot be ambiguous.
    if not card["story"] and source["stories"]:
        for story in source["stories"]:
            if not story["text"]:
                continue
            record = {"speaker": source["name"], "kind": "密录", "title": story["name"],
                      "url": stable_url(story), "revid": story["revid"],
                      "summary": story["intro"] + "\n" + excerpt(story["text"], 5000)}
            resolved = add_scenes(card, [record], cache.parent / "record-card-cache", model)["scenes"]
            if resolved:
                card = dict(card, story=f"《{story['name']}》{resolved[0]['summary']}",
                            story_material="密录", story_source=record["url"])
                break
    if not card["story"] and (note := REVIEWED.get(str(source["revid"]), {}).get(source["name"])):
        card = dict(card, story=note, story_material="档案", story_source=stable_url(source))
    card["page"] = "https://prts.wiki/w/" + quote(source["name"].replace(" ", "_"))
    return add_scenes(card, records, cache.parent / "scene-card-cache", model)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=ROOT / "build/prts-social")
    parser.add_argument("--output", type=Path, default=ROOT / "assets/social/operator_cards.json")
    parser.add_argument("--workers", type=int, default=6, choices=range(1, 17))
    parser.add_argument("--model", default="qwen-plus")
    args = parser.parse_args()
    roster = json.loads((args.input / "roster.json").read_text(encoding="utf-8"))
    names = set(roster["operators"].values())
    if len(names) != len(roster["operators"]) or not names:
        parser.error("名录为空或有重名条目。")
    narratives = json.loads((args.input / "narrative/operators.json").read_text(encoding="utf-8"))
    cache = args.input / "card-cache"
    cards = {}
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        jobs = {}
        for operator_id, name in roster["operators"].items():
            src = json.loads((args.input / "sources" / (operator_id + ".json")).read_text(encoding="utf-8"))
            if (src["id"], src["name"]) != (operator_id, name):
                parser.error(f"来源不匹配 {operator_id}")
            jobs[pool.submit(process, src, names, cache, args.model, narratives.get(name, []))] = name
        for job in as_completed(jobs):
            try:
                cards[jobs[job]] = job.result()
            except Exception as exc:
                for pending in jobs:
                    pending.cancel()
                raise RuntimeError(f"{jobs[job]} 角色卡生成失败") from exc
            if len(cards) % 40 == 0:
                print(f"{len(cards)}/{len(jobs)}", flush=True)
    atomic_json(args.output, {"schema_version": 1, "model": args.model,
                              "attribution": "PRTS 玩家共同构筑的明日方舟中文 Wiki 贡献者；游戏内容归原权利人所有。",
                              "wiki_license": "https://creativecommons.org/licenses/by-nc-sa/4.0/",
                              "adaptation": "简介、履历和情节为资料摘要；traits 为模型推断；relations 是材料所见往来，不代表好感。",
                              "source": roster["url"], "cards": dict(sorted(cards.items()))})
    args.output.chmod(0o644)
    print(f"{len(cards)} cards → {args.output}", flush=True)


if __name__ == "__main__":
    main()
