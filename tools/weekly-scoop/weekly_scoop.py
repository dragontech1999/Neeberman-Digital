#!/usr/bin/env python3
"""Friday Max & Friends comic.

Picks this week's news, skips stories already told unless they are still on
the front pages, draws a 30-page issue locked to the café comic, and publishes
it to www.neebermandigital.com.

Run from the site repo:
  python3 tools/weekly-scoop/weekly_scoop.py plan
  python3 tools/weekly-scoop/weekly_scoop.py run

On Friday this writes the issue script. The comic is drawn in Cursor
from that script and the reference pages, then published. No API key.
"""

from __future__ import annotations

import argparse
import html
import json
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TOOL = Path(__file__).resolve().parent
LEDGER_PATH = TOOL / "ledger.json"
STYLE_PATH = TOOL / "style_lock.txt"
BUILD = TOOL / "build"
ISSUES = TOOL / "issues"
LOGS = TOOL / "logs"
SCOOP = ROOT / "scoop"
REFERENCES = [
    TOOL / "references" / "canon-cover.jpg",
    TOOL / "references" / "canon-page.jpg",
    TOOL / "references" / "canon-board.jpg",
]
SITE_INDEX = ROOT / "index.html"
SCOOP_INDEX = SCOOP / "index.html"
PDF_NAME = "Max-and-Friends-The-Weekly-Scoop.pdf"

FEEDS = [
    ("Google News", "https://news.google.com/rss?hl=en-AU&gl=AU&ceid=AU:en"),
    ("BBC", "https://feeds.bbci.co.uk/news/world/rss.xml"),
    ("ABC", "https://www.abc.net.au/news/feed/51120/rss.xml"),
    ("Guardian", "https://www.theguardian.com/world/rss"),
    ("Guardian science", "https://www.theguardian.com/science/rss"),
    ("New York Times", "https://rss.nytimes.com/services/xml/rss/nyt/World.xml"),
]

STOP = set(
    """
    a an the and or of to for in on at by from with as is are was were be been
    it its this that these those after over into about says said will would
    their his her they them you your not just than then also more most new
    news week friday update report reports
    """.split()
)

BLOCK = re.compile(
    r"\b(killed|murder(?:ed|s)?|massacre|rape|raped|porn|nude|airstrike|"
    r"missile|beheaded|suicide|execution|shot dead|die[sd]?|deaths?|"
    r"drown(?:ed|ing)?|tragedy|victims?)\b",
    re.I,
)

DATE_RE = re.compile(r"Friday \d{1,2} [A-Za-z]+ \d{4}")


def log(message: str) -> None:
    LOGS.mkdir(parents=True, exist_ok=True)
    line = f"{datetime.now().isoformat(timespec='seconds')} {message}"
    print(line, flush=True)
    with (LOGS / "weekly-scoop.log").open("a", encoding="utf-8") as handle:
        handle.write(line + "\n")


def load_ledger() -> dict:
    return json.loads(LEDGER_PATH.read_text(encoding="utf-8"))


def save_ledger(ledger: dict) -> None:
    LEDGER_PATH.write_text(json.dumps(ledger, indent=2) + "\n", encoding="utf-8")


def friday_of(day: date) -> date:
    return day + timedelta(days=(4 - day.weekday()) % 7) if day.weekday() != 4 else day


def label_for(day: date) -> str:
    return f"Friday {day.day} {day.strftime('%B')} {day.year}"


def tokens(text: str) -> set[str]:
    words = re.findall(r"[a-z0-9']+", text.lower())
    return {word for word in words if word not in STOP and len(word) > 2}


def jaccard(left: set[str], right: set[str]) -> float:
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


def fetch(url: str) -> bytes:
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": (
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
            )
        },
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read()


def first_sentence(text: str) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    for part in re.split(r"(?<=[.!?])\s+", text):
        part = part.strip()
        if len(part) >= 40 and part[:1].isupper():
            return clip(part, 160)
    return clip(text, 150)


def parse_feed(source: str, payload: bytes, now: datetime) -> list[dict]:
    root = ET.fromstring(payload)
    items = []
    for node in root.iter("item"):
        title = html.unescape("".join(node.findtext("title") or "").strip())
        title = re.sub(r"\s+-\s+[^-]+$", "", title).strip()
        summary = re.sub(r"<[^>]+>", " ", node.findtext("description") or "")
        summary = html.unescape(re.sub(r"\s+", " ", summary)).strip()
        if summary.lower().startswith(title.lower()):
            summary = summary[len(title) :].strip(" .-")
        summary = first_sentence(summary)
        if re.search(r"headlines|watch:|all rights reserved|click here", summary, re.I):
            summary = title + "."
        published = node.findtext("pubDate") or ""
        try:
            when = parsedate_to_datetime(published)
            if when.tzinfo is None:
                when = when.replace(tzinfo=timezone.utc)
        except (TypeError, ValueError):
            when = now
        age = now - when
        if age > timedelta(days=8) or age < timedelta(hours=-6):
            continue
        if len(title.split()) < 4 or BLOCK.search(title) or BLOCK.search(summary):
            continue
        if re.search(
            r"\b(cricket|football|premier league|nba|afl|tennis|golf|shield|masters|australian open|wicket)\b",
            title,
            re.I,
        ):
            continue
        items.append(
            {
                "source": source,
                "title": title,
                "summary": summary or title,
                "when": when.isoformat(),
                "age_hours": age.total_seconds() / 3600,
                "tokens": tokens(title + " " + summary),
            }
        )
    return items


def collect_news(now: datetime) -> list[dict]:
    found = []
    for source, url in FEEDS:
        try:
            found.extend(parse_feed(source, fetch(url), now))
            log(f"read {source}")
        except (urllib.error.URLError, ET.ParseError, TimeoutError, OSError) as error:
            log(f"skip {source}: {error}")
            if "429" in str(error):
                try:
                    found.extend(parse_feed(source, fetch(url), now))
                    log(f"read {source} on retry")
                except (urllib.error.URLError, ET.ParseError, TimeoutError, OSError) as again:
                    log(f"skip {source} retry: {again}")
    return found


def cluster_items(items: list[dict]) -> list[dict]:
    groups: list[dict] = []
    for item in sorted(items, key=lambda row: row["age_hours"]):
        placed = False
        for group in groups:
            if jaccard(item["tokens"], group["tokens"]) >= 0.34:
                group["items"].append(item)
                group["tokens"] |= item["tokens"]
                placed = True
                break
        if not placed:
            groups.append({"items": [item], "tokens": set(item["tokens"])})
    clusters = []
    for group in groups:
        members = group["items"]
        sources = {member["source"] for member in members}
        recent = [member for member in members if member["age_hours"] <= 72]
        recent_sources = {member["source"] for member in recent}
        lead = min(members, key=lambda member: member["age_hours"])
        forefront = len(recent_sources) >= 2 and len(recent) >= 2
        score = len(sources) * 3 + len(members) + (4 if forefront else 0)
        score += max(0, 5 - lead["age_hours"] / 24)
        if len(sources) < 2:
            score -= 3
        if re.search(
            r"\b(cricket|football|premier league|nba|afl|tennis|golf|shield|masters|australian open|wicket)\b",
            lead["title"],
            re.I,
        ):
            score -= 8
        clusters.append(
            {
                "title": lead["title"],
                "summary": lead["summary"],
                "tokens": group["tokens"],
                "sources": sorted(sources),
                "score": score,
                "forefront": forefront,
                "short": short_title(lead["title"]),
            }
        )
    clusters.sort(key=lambda row: row["score"], reverse=True)
    return clusters


def short_title(title: str) -> str:
    words = title.replace(":", " ").split()
    chosen = " ".join(words[:4])
    if len(chosen) <= 32:
        return chosen.strip(" .")
    return chosen[:32].rsplit(" ", 1)[0].strip(" .")


def story_names(title: str) -> list[str]:
    found = []
    for word in re.findall(r"[A-Za-zÀ-ÿ0-9']+", title):
        cleaned = word.lower().replace("ñ", "n")
        if cleaned in STOP or len(cleaned) < 2 or cleaned in found:
            continue
        if word[:1].isupper() or len(cleaned) >= 5:
            found.append(cleaned)
    return found[:6]


def prior_match(cluster: dict, ledger: dict) -> dict | None:
    """Same story if its names show up again, even with a new angle."""
    text = (cluster["title"] + " " + cluster["summary"]).lower().replace("ñ", "n")
    best = None
    best_score = 0
    for issue in ledger["issues"]:
        for story in issue["stories"]:
            names = story.get("keywords") or story_names(story["title"])
            hits = [
                name
                for name in names
                if re.search(r"\b" + re.escape(name.replace("ñ", "n")) + r"\b", text)
            ]
            strong = [name for name in hits if len(name) >= 6]
            score = len(hits) + (2 if strong else 0)
            if score > best_score and (len(hits) >= 2 or strong):
                best_score = score
                best = {"score": score, "issue": issue, "story": story}
    return best


def choose_stories(clusters: list[dict], ledger: dict) -> list[dict]:
    fresh = []
    continuing = []
    for cluster in clusters:
        match = prior_match(cluster, ledger)
        if match is None:
            fresh.append({**cluster, "mode": "new", "prior": None})
        elif cluster["forefront"]:
            continuing.append(
                {
                    **cluster,
                    "mode": "update",
                    "prior": match["issue"]["label"],
                    "prior_title": match["story"]["title"],
                }
            )
    chosen = fresh[:5]
    if len(chosen) < 5:
        chosen.extend(continuing[: 5 - len(chosen)])
    if len(chosen) < 4:
        raise SystemExit(
            f"only {len(chosen)} suitable stories this week; not publishing a thin issue"
        )
    while len(chosen) < 5 and clusters:
        # Should not happen once the check above passed with updates included.
        break
    if len(chosen) < 5:
        raise SystemExit(
            f"only {len(chosen)} stories after the repeat check; not publishing"
        )
    return chosen[:5]


def clip(text: str, limit: int) -> str:
    text = re.sub(r"\s+", " ", text).strip().strip('"')
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(" ", 1)[0].rstrip(".,;:")
    return cut + "."


def page(number: int, header: str, bubbles: list[tuple[str, str]], takeaway: list[str], extra: str = "") -> dict:
    return {
        "number": number,
        "file": f"{number:02d}.jpg",
        "header": header,
        "bubbles": [{"who": who, "text": text} for who, text in bubbles],
        "takeaway": takeaway,
        "extra": extra,
        "alt": header,
    }


def chapter_pages(story: dict, start: int, nxt: str | None) -> list[dict]:
    fact = clip(story["summary"], 120)
    short = story["short"]
    if story["mode"] == "update":
        opener = f"THIS IS STILL ON THE FRONT PAGE. WE COVERED THE BASICS ON {story['prior'].upper()}."
        hoot = f"HERE IS WHAT CHANGED, NOT THE WHOLE LESSON AGAIN. {fact}"
    else:
        opener = f"BIG NEWS THIS WEEK. {short.upper()}."
        hoot = fact
    tease = f"NEXT UP: {nxt.upper()}." if nxt else "NEXT: WHAT THIS FRIDAY ADDS UP TO."
    return [
        page(
            start,
            "THIS FRIDAY AT THE BUSH CAFÉ",
            [
                ("Max", clip(opener, 110)),
                ("Hoot", clip(hoot, 140)),
                ("Joey", "SAME RULE AS ALWAYS. CURIOSITY FIRST. PANIC NEVER."),
            ],
            [short + ".", clip(fact, 90), "Check a trusted source.", "Curious, not panicked."],
            extra=f'TV screen text exactly: "NEWS TODAY" / "{short.upper()}" / "{clip(fact, 90)}"',
        ),
        page(
            start + 1,
            "THE CAREFUL PART",
            [
                ("Max", "SO WHAT SHOULD WE ACTUALLY REMEMBER?"),
                ("Hoot", clip(fact, 140)),
                ("Coco", "A HEADLINE IS THE START OF THE FACT, NOT THE WHOLE FACT."),
            ],
            ["Hold the careful sentence.", "One report is not the whole story.", "Ask what changed.", "Skip the panic."],
        ),
        page(
            start + 2,
            "WHO THIS TOUCHES",
            [
                ("Wally", "THIS REACHES ORDINARY DAYS, NOT JUST A STUDIO DESK."),
                ("Ruby", "IF IT SOUNDS HUGE, FIND A SECOND TRUSTED REPORT."),
                ("Bruno", "DO NOT PASS ON A RUMOUR JUST BECAUSE IT IS LOUD."),
            ],
            ["People feel this in daily life.", "Look for a second trusted report.", "Do not spread a rumour.", "Be kind while you check."],
        ),
        page(
            start + 3,
            "WHAT WE CAN DO",
            [
                ("Max", "WE DO NOT NEED TO FIX THE WHOLE WORLD BEFORE LUNCH."),
                ("Hoot", "READ THE FACT. THEN DECIDE WHAT ONE SMALL THING IS YOURS."),
                ("Bandit", "A STRANGER'S SCARY LINK IS NOT THE UPDATE."),
            ],
            ["Read one trusted report.", "Ignore surprise links.", "Do one small useful thing.", "Leave the rumour there."],
        ),
        page(
            start + 4,
            "IN ONE PAGE",
            [
                ("Max", clip(f"THAT IS {short.upper()}. HOLD THE FACT.", 100)),
                ("Hoot", tease),
            ],
            [short + ".", clip(fact, 90), "Checked, not copied.", tease.capitalize()],
        ),
    ]


def finale_pages(stories: list[dict], day_label: str) -> list[dict]:
    lines = [(stories[i]["short"], clip(stories[i]["summary"], 80)) for i in range(5)]
    bubbles = [("Max", "FIVE STORIES. ONE HABIT. SLOW DOWN AND CHECK THE FACT.")]
    mouths = ["Hoot", "Coco", "Joey", "Ruby", "Wally"]
    for mouth, (short, _fact) in zip(mouths, lines):
        bubbles.append((mouth, clip(short.upper() + " IS ON THE TABLE TODAY.", 90)))
    board = " ".join(f"{short}." for short, _fact in lines)
    return [
        page(26, "SO WHAT DOES THIS FRIDAY ADD UP TO?", bubbles[:6], ["Hold the facts.", "Skip the panic."]),
        page(
            27,
            "THE BIG PICTURE",
            [("Hoot", "DIFFERENT HEADLINES. THE SAME GOOD HABIT.")],
            ["Care for the systems you share.", "Check the fact before you share it.", "Kind, and curious."],
            extra="A wooden board titled exactly \"THE BIG PICTURE\" with these five rows: "
            + " | ".join(f"{short}: {fact}" for short, fact in lines),
        ),
        page(
            28,
            "A SMALL WEEKEND PLAN",
            [
                ("Max", "SMALL PLANS BEAT A NOISY WEEKEND."),
                ("Coco", "CHECK ONE TRUSTED SOURCE FOR THE STORY THAT STUCK WITH YOU."),
                ("Ruby", "MESSAGE ONE PERSON WHO MIGHT NEED A HAND."),
            ],
            ["Check one trusted report.", "Ignore stranger links.", "Look after your people.", "Rest if you feel unwell."],
        ),
        page(
            29,
            "MYTHS AND FACTS FROM TODAY",
            [("Max", "IF IT SOUNDS HUGE, CHECK WHICH HALF IS THE FACT.")],
            ["The headline is not the whole story."] + [clip(fact, 70) for _short, fact in lines[:3]],
            extra="Five myth/fact rows. Each myth is \"The headline is the whole story.\" "
            "Each fact is one of: " + " | ".join(fact for _short, fact in lines),
        ),
        page(
            30,
            "SEE YOU NEXT SCOOP",
            [("Max", "THAT IS THE WEEK. SEE YOU NEXT FRIDAY.")],
            [clip(short, 40) for short, _fact in lines],
            extra=(
                "Full farewell splash, not a cramped grid. The whole crew waves. "
                f'Logo exactly "Max & Friends". Ribbon exactly "The Weekly Scoop". '
                f'Bottom strip exactly "SEE YOU NEXT SCOOP." "{day_label.upper()}" '
                '"Real news. Honest chats. Simple takeaways." Exactly eight characters. Only one rabbit.'
            ),
        ),
    ]


def build_issue(stories: list[dict], day: date) -> dict:
    pages = []
    for index, story in enumerate(stories):
        nxt = stories[index + 1]["short"] if index + 1 < len(stories) else None
        pages.extend(chapter_pages(story, index * 5 + 1, nxt))
    pages.extend(finale_pages(stories, label_for(day)))
    if len(pages) != 30:
        raise SystemExit(f"expected 30 pages, built {len(pages)}")
    cover = {
        "number": 0,
        "file": "00-cover.jpg",
        "alt": f"Max and Friends cover for {label_for(day)}",
        "prompt_extra": (
            "Full-bleed comic COVER, no interior panels. "
            'Huge logo exactly "Max & Friends". Red ribbon exactly "The Weekly Scoop". '
            'Cream badge exactly "Real news. Honest chats. Simple takeaways." '
            "Max is largest, winking, thumbs-up. The other seven crew members stand behind him on the deck. "
            "Five stacked headline cards, text exactly: "
            + " | ".join(story["short"].upper() for story in stories)
            + f'. Bottom banner exactly "{label_for(day).upper()}". Starburst exactly "THIS WEEK".'
        ),
    }
    return {
        "date": day.isoformat(),
        "label": label_for(day),
        "stories": [
            {
                "title": story["title"],
                "short": story["short"],
                "summary": story["summary"],
                "mode": story["mode"],
                "prior": story.get("prior"),
                "keywords": story_names(story["title"]),
                "sources": story["sources"],
            }
            for story in stories
        ],
        "cover": cover,
        "pages": pages,
    }


def style_text() -> str:
    return STYLE_PATH.read_text(encoding="utf-8").strip()


def prompt_for(issue: dict, spec: dict) -> str:
    if spec["file"] == "00-cover.jpg":
        body = spec["prompt_extra"]
    else:
        lines = [f'Page {spec["number"]}. Header exactly: "{spec["header"]}".']
        for bubble in spec["bubbles"]:
            lines.append(f'{bubble["who"]} speech bubble exactly: "{bubble["text"]}"')
        if spec.get("extra"):
            lines.append(spec["extra"])
        lines.append(
            'Bottom red brush banner exactly "MAX TAKEAWAY!" and a yellow card with these lines exactly: '
            + " | ".join(f'"{line}"' for line in spec["takeaway"])
        )
        lines.append(f'Page number "{spec["number"]}" in the corner.')
        lines.append(
            "Layout: square multi-panel comic page like the reference interior page, "
            "thick black borders, cream speech bubbles, Bush Café background. "
            "Each named character appears at most once. No extra animals. No real human faces."
        )
        body = " ".join(lines)
    return style_text() + "\n\nDRAW THIS PAGE.\n" + body


def prepare_issue(issue: dict, staging: Path) -> None:
    staging.mkdir(parents=True, exist_ok=True)
    prompts = staging / "prompts"
    prompts.mkdir(exist_ok=True)
    for spec in [issue["cover"], *issue["pages"]]:
        (prompts / f"{spec['file']}.txt").write_text(prompt_for(issue, spec), encoding="utf-8")
    (staging / "issue.json").write_text(json.dumps(issue, indent=2) + "\n", encoding="utf-8")
    log(f"prepared {staging}")


def make_thumbs_and_pdf(staging: Path) -> None:
    from PIL import Image

    thumbs = staging / "thumbs"
    thumbs.mkdir(exist_ok=True)
    images = []
    for name in ["00-cover.jpg", *[f"{number:02d}.jpg" for number in range(1, 31)]]:
        image = Image.open(staging / name).convert("RGB")
        image = image.resize((1024, 1024), Image.Resampling.LANCZOS)
        image.save(staging / name, quality=90)
        thumb = image.copy()
        thumb.thumbnail((180, 180), Image.Resampling.LANCZOS)
        thumb.save(thumbs / name, quality=60, optimize=True)
        images.append(image)
    images[0].save(
        staging / PDF_NAME,
        save_all=True,
        append_images=images[1:],
        resolution=120.0,
    )


def js_string(text: str) -> str:
    return json.dumps(text, ensure_ascii=False)


def update_reader(issue: dict) -> None:
    html_text = SCOOP_INDEX.read_text(encoding="utf-8")
    html_text = DATE_RE.sub(issue["label"], html_text)
    titles = ", ".join(story["short"] for story in issue["stories"])
    lede = (
        f"A 30-page explainer from the Bush Café. This week: {titles}. "
        "Real news, told simply. Health pages are public context, not a diagnosis."
    )
    html_text = re.sub(
        r'(<p id="scoop-lede">)(.*?)(</p>)',
        lambda match: match.group(1) + lede + match.group(3),
        html_text,
        count=1,
        flags=re.S,
    )
    description = (
        f"Max & Friends News. The Weekly Scoop for {issue['label']}: "
        f"a 30-page explainer comic on {titles}."
    )
    html_text = re.sub(
        r'(<meta name="description" content=")(.*?)(">)',
        lambda match: match.group(1) + description + match.group(3),
        html_text,
        count=1,
    )
    SCOOP_INDEX.write_text(html_text, encoding="utf-8")
    write_edition(issue, lede)

    home = SITE_INDEX.read_text(encoding="utf-8")
    home = DATE_RE.sub(issue["label"], home)
    SITE_INDEX.write_text(home, encoding="utf-8")


def publish_files(staging: Path, issue: dict | None = None) -> None:
    pages = SCOOP / "pages"
    thumbs = SCOOP / "thumbs"
    pages.mkdir(exist_ok=True)
    thumbs.mkdir(exist_ok=True)
    archive = None
    if issue:
        archive = SCOOP / "issues" / issue["date"]
        (archive / "pages").mkdir(parents=True, exist_ok=True)
        (archive / "thumbs").mkdir(parents=True, exist_ok=True)
    for name in ["00-cover.jpg", *[f"{number:02d}.jpg" for number in range(1, 31)]]:
        shutil.copy2(staging / name, pages / name)
        shutil.copy2(staging / "thumbs" / name, thumbs / name)
        if archive:
            shutil.copy2(staging / name, archive / "pages" / name)
            shutil.copy2(staging / "thumbs" / name, archive / "thumbs" / name)
    shutil.copy2(staging / PDF_NAME, SCOOP / PDF_NAME)
    if archive:
        shutil.copy2(staging / PDF_NAME, archive / PDF_NAME)


def write_edition(issue: dict, lede: str) -> None:
    date = issue["date"]
    pages = [[f"issues/{date}/pages/00-cover.jpg", "Cover", issue["cover"]["alt"]]]
    for spec in issue["pages"]:
        pages.append([f"issues/{date}/pages/{spec['file']}", f"Page {spec['number']}", spec["alt"]])
    chapters = [[0, "Cover"]]
    for index, story in enumerate(issue["stories"]):
        chapters.append([index * 5 + 1, story["short"]])
    chapters.append([26, "Friday close"])
    meta = {
        "id": date,
        "label": issue["label"],
        "short": issue["label"].replace("Friday ", ""),
        "lede": lede,
        "pdf": f"issues/{date}/{PDF_NAME}",
        "pages": pages,
        "chapters": chapters,
    }
    folder = SCOOP / "issues" / date
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "meta.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    editions = []
    for meta_path in sorted((SCOOP / "issues").glob("*/meta.json"), reverse=True):
        editions.append(json.loads(meta_path.read_text(encoding="utf-8")))
    catalog = {"latest": editions[0]["id"], "editions": editions}
    (SCOOP / "editions.json").write_text(json.dumps(catalog, indent=2) + "\n", encoding="utf-8")


def git(*args: str) -> None:
    subprocess.run(["git", *args], cwd=ROOT, check=True)


def publish_git(issue: dict) -> None:
    git("add", "--", "index.html", "scoop", "tools/weekly-scoop/ledger.json", "tools/weekly-scoop/issues", "tools/weekly-scoop/weekly_scoop.py")
    status = subprocess.run(["git", "status", "--porcelain"], cwd=ROOT, check=True, capture_output=True, text=True)
    if not status.stdout.strip():
        log("nothing new to commit")
        return
    message = f"Publish the Max & Friends Weekly Scoop for {issue['label']}.\n"
    subprocess.run(["git", "commit", "-m", message], cwd=ROOT, check=True)
    git("push", "origin", "HEAD")
    log("pushed to www.neebermandigital.com")


def record(issue: dict) -> None:
    ledger = load_ledger()
    ledger["issues"] = [row for row in ledger["issues"] if row["date"] != issue["date"]]
    ledger["issues"].append(
        {
            "date": issue["date"],
            "label": issue["label"],
            "stories": [
                {"title": story["title"], "keywords": story["keywords"]}
                for story in issue["stories"]
            ],
        }
    )
    ledger["issues"].sort(key=lambda row: row["date"])
    save_ledger(ledger)
    ISSUES.mkdir(parents=True, exist_ok=True)
    (ISSUES / f"{issue['date']}.json").write_text(
        json.dumps(issue, indent=2) + "\n", encoding="utf-8"
    )


def already_published(day: date) -> bool:
    return any(row["date"] == day.isoformat() for row in load_ledger()["issues"])


def make_issue(day: date) -> dict:
    now = datetime.now(timezone.utc)
    items = collect_news(now)
    if len(items) < 8:
        raise SystemExit(f"only {len(items)} news items came back; not guessing a comic")
    stories = choose_stories(cluster_items(items), load_ledger())
    return build_issue(stories, day)


def command_plan(day: date) -> None:
    issue = make_issue(day)
    for story in issue["stories"]:
        prior = f" (update since {story['prior']})" if story["mode"] == "update" else ""
        print(f"- {story['short']}: {story['title']}{prior}")
        print(f"  {story['summary']}")


def command_prepare(day: date, force: bool) -> None:
    if already_published(day) and not force:
        log(f"{label_for(day)} is already in the ledger")
        return
    issue = make_issue(day)
    for story in issue["stories"]:
        log(f"story {story['mode']}: {story['title']}")
    prepare_issue(issue, BUILD / day.isoformat())


def command_publish(day: date) -> None:
    staging = BUILD / day.isoformat()
    names = ["00-cover.jpg", *[f"{number:02d}.jpg" for number in range(1, 31)]]
    missing = [name for name in names if not (staging / name).exists()]
    if missing:
        raise SystemExit(f"missing drawings: {', '.join(missing)}")
    issue = json.loads((staging / "issue.json").read_text(encoding="utf-8"))
    make_thumbs_and_pdf(staging)
    publish_files(staging, issue)
    update_reader(issue)
    record(issue)
    publish_git(issue)


def main() -> None:
    parser = argparse.ArgumentParser(description="Friday Max & Friends Weekly Scoop")
    parser.add_argument("command", choices=["plan", "prepare", "publish", "run"])
    parser.add_argument("--date", help="Issue Friday as YYYY-MM-DD")
    parser.add_argument("--force", action="store_true", help="Redraw and replace an issue already published")
    args = parser.parse_args()
    if args.date:
        day = date.fromisoformat(args.date)
    else:
        day = date.today()
    if day.weekday() != 4 and not args.date:
        raise SystemExit("This publishes on Friday. Pass --date YYYY-MM-DD to plan another day.")
    if day.weekday() != 4:
        raise SystemExit(f"{day.isoformat()} is not a Friday")
    if args.command == "plan":
        command_plan(day)
    elif args.command == "publish":
        command_publish(day)
    else:
        command_prepare(day, args.force)


if __name__ == "__main__":
    try:
        main()
    except SystemExit as error:
        if error.code not in (0, None):
            log(str(error.code) if not isinstance(error.code, int) else f"exit {error.code}")
        raise
