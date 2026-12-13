"""Download revisioned PRTS operator profiles and personal story scripts (standard library)."""

import argparse
import gzip
import html
import json
import re
import ssl
import sys
import time
from tempfile import NamedTemporaryFile
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

API = "https://prts.wiki/api.php"
CATEGORY = "Category:干员"
DEFAULT_DIR = Path(__file__).resolve().parents[1] / "build/prts-social"


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as tmp:
        json.dump(data, tmp, ensure_ascii=False, indent=2)
        tmp.write("\n")
    Path(tmp.name).replace(path)


def query(**params):
    url = API + "?" + urlencode(dict(format="json", formatversion=2, maxlag=5, **params))
    request = Request(url, headers={
        "User-Agent": "ArknightsDesktopPet/1.0 (github.com/tangjiewei0336/arknights-desktop-pet)",
        "Accept-Encoding": "gzip",
    })
    context = ssl.create_default_context()
    if sys.platform == "darwin" and Path("/etc/ssl/cert.pem").exists():
        context.load_verify_locations("/etc/ssl/cert.pem")
    for attempt in range(5):
        delay = 2 ** attempt
        try:
            time.sleep(.3)
            with urlopen(request, context=context, timeout=35) as response:
                data = response.read()
                if response.headers.get("Content-Encoding") == "gzip":
                    data = gzip.decompress(data)
                result = json.loads(data)
            if "error" not in result:
                return result
            if result["error"]["code"] != "maxlag":
                raise RuntimeError(result["error"])
            delay = max(5, delay)
        except HTTPError as exc:
            if exc.code != 429 and exc.code < 500:
                raise
            after = exc.headers.get("Retry-After", "")
            if after.isdigit():
                delay = max(delay, int(after))
        except (URLError, TimeoutError):
            if attempt == 4:
                raise
        time.sleep(delay)
    raise RuntimeError("PRTS repeatedly unavailable")


def roster(category=CATEGORY):
    names, cursor = [], {}
    while True:
        data = query(action="query", list="categorymembers", cmtitle=category,
                     cmnamespace=0, cmlimit=500, **cursor)
        names.extend(entry["title"] for entry in data["query"]["categorymembers"])
        cursor = data.get("continue")
        if not cursor:
            return names


def chunks(items, count):
    for start in range(0, len(items), count):
        yield items[start:start + count]


class Pages:
    def __init__(self, root):
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)

    def get(self, titles):
        pages = {}
        for batch in chunks(sorted(set(titles)), 35):
            lookup = query(action="query", titles="|".join(batch), prop="info")
            need = []
            for page in lookup["query"]["pages"]:
                if page.get("missing"):
                    continue
                path = self.root / f"{page['pageid']}-{page['lastrevid']}.json"
                if path.exists():
                    pages[page["title"]] = json.loads(path.read_text(encoding="utf-8"))
                else:
                    need.append(page)
            for part in chunks(need, 12):
                ids = "|".join(str(p["lastrevid"]) for p in part)
                result = query(action="query", revids=ids, prop="revisions",
                               rvprop="ids|timestamp|content", rvslots="main")
                for page in result["query"]["pages"]:
                    rev = page["revisions"][0]
                    rec = dict(name=page["title"], pageid=page["pageid"], revid=rev["revid"],
                               timestamp=rev["timestamp"], text=rev["slots"]["main"]["content"])
                    save(self.root / f"{rec['pageid']}-{rec['revid']}.json", rec)
                    pages[rec["name"]] = rec
        return pages


def clean(value):
    value = re.sub(r"<!--.*?-->", "", value, flags=re.S)
    value = re.sub(r"<br\s*/?>", "\n", value, flags=re.I)
    value = re.sub(r"</?(?:span|p|div|small|big|b|i|ref)\b[^>]*>", "", value, flags=re.I)
    value = re.sub(r"\[\[(?:[^\[\]|]+\|)?([^\[\]]+)\]\]", r"\1", value)
    return html.unescape(value).strip()


def fields(text):
    # Multiline MediaWiki template parameters stop at the next parameter or closing template.
    return {m[1].strip(): m[2].strip() for m in re.finditer(
        r"^\|([^\n|=]+)=(.*?)(?=^\||^\}\}|^==|\Z)", text, re.M | re.S)}


def page_url(name, rev=None):
    if rev:
        return f"https://prts.wiki/index.php?oldid={rev}"
    return "https://prts.wiki/w/" + quote(name.replace(" ", "_"), safe="/")


def record(page):
    text = re.sub(r"<!--.*?-->", "", page["text"], flags=re.S)
    params = fields(text)
    char_id = params.get("干员id", "")
    if not re.fullmatch(r"char_\w+", char_id):
        raise ValueError(f"missing game id for {page['name']}: {char_id!r}")
    archives = {}
    for key, title in params.items():
        if re.fullmatch(r"档案\d+", key) and params.get(key + "文本"):
            archives[clean(title)] = clean(params[key + "文本"])
    stories = []
    for block in re.findall(r"\{\{干员密录/list\b(.*?)^\}\}", text, re.S | re.M | re.I):
        story = fields(block)
        for key, path in story.items():
            if re.fullmatch(r"storyTxt\d+", key, re.I):
                title = path.strip().replace("{{FULLPAGENAME}}", page["name"]).replace("_", " ")
                n = re.search(r"\d+$", key)[0]
                stories.append(dict(
                    name=story.get("storySetName", title), intro=clean(story.get("storyIntro" + n, "")),
                    title=title, url=page_url(title),
                ))
    metadata_fields = ("职业", "分支", "所属国家", "所属组织", "所属团队", "出身地", "种族", "战斗经验")
    return dict(
        id=char_id, name=page["name"],
        intro="\n".join(clean(params[k]) for k in ("干员简介", "干员简介补充") if params.get(k)),
        profile=archives.get("客观履历") or archives.get("学生概况", ""),
        archives=archives, stories=stories,
        metadata={k: clean(params[k]) for k in metadata_fields if params.get(k)},
        pageid=page["pageid"], revid=page["revid"], url=page_url(page["name"], page["revid"]),
    )


def dialogue(wikitext):
    # Story scripts mix narration and [name="speaker"] dialogue with engine directives.
    text = wikitext.split("文本数据=", 1)[-1].split("\n}}", 1)[0]
    lines = []
    for row in text.splitlines():
        row = row.strip()
        speaker = re.match(r'^\[name\s*=\s*"([^"]+)"\]\s*(.+)', row, re.I)
        if speaker:
            lines.append(speaker[1] + "：" + clean(speaker[2]))
        elif row.lower().startswith("[sticker("):
            caption = re.search(r'\btext\s*=\s*"((?:\\.|[^"\\])*)"', row, re.I)
            if caption:
                lines.append(clean(caption[1].replace(r"\n", "\n")))
        elif row and not row.startswith(("[", "{", "|", "}", "<!--")):
            lines.append(clean(row))
    return "\n".join(lines)


def sync(root):
    cache = Pages(root / "revisions")
    mode_only = set(roster("Category:专属干员"))
    names = sorted(set(roster()) | mode_only)
    print(f"PRTS operator category: {len(names)} pages", flush=True)
    seen = {}
    # Stream complete batches for downstream summarizers. Reuse cached immutable revisions.
    for batch in chunks(names, 35):
        pages = cache.get(batch)
        if set(batch) != set(pages):
            raise ValueError(f"Missing operator pages: {set(batch) - set(pages)}")
        records = [record(page) for page in pages.values()]
        titles = [s["title"] for r in records for s in r["stories"]]
        story_pages = cache.get(titles)
        data_titles = [name + "/data" for name, page in story_pages.items()
                       if "{{:{{PAGENAME}}/data}}" in page["text"]]
        data_pages = cache.get(data_titles)
        for r in records:
            r["mode_only"] = r["name"] in mode_only
            for s in r["stories"]:
                page = story_pages.get(s["title"])
                if page:
                    source = data_pages.get(s["title"] + "/data", page)
                    s.update(revid=source["revid"], url=page_url(source["name"], source["revid"]),
                             text=dialogue(source["text"]))
                else:
                    s.update(revid=None, text="")
            if r["id"] in seen:
                raise ValueError(f"Duplicate operator id: {r['id']}: {seen[r['id']]} and {r['name']}")
            seen[r["id"]] = r["name"]
            save(root / "sources" / (r["id"] + ".json"), r)
        print(f"Saved {len(seen)}/{len(names)} sources", flush=True)
    save(root / "roster.json", dict(category=CATEGORY, url=page_url("分类:干员"), operators=seen))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--cache", type=Path, default=DEFAULT_DIR)
    sync(cli.parse_args().cache)
