#!/usr/bin/env python3
"""
Automated site-integrity QA check for hgleitao/reptile-genomics.

Validates all three live hubs (Reptiles, Amphibians, Sex Chromosomes):
- Required files & markdown reports exist and are non-empty
- HTML structure (no duplicate IDs, matching tab/panel targets, relative links exist)
- Embedded ITEMS JSON parses cleanly, has no duplicate DOIs, valid URLs & dates,
  and no </script> injection hazards
- Displayed hero stat numbers match computed ITEMS statistics
- Interactive filter integrity (.bar-row.clickable listeners, clade chip coverage)
- SEO, OpenGraph, canonical URL, RSS autodiscovery, and accessibility metadata
- JavaScript syntax validation via `node --check` (when Node.js is available)
- RSS 2.0 XML validity, atom:link self, lastBuildDate, RFC 822 pubDates,
  unique <guid>, non-empty <description>, and sync with top ITEMS entries
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from collections import Counter
from email.utils import parsedate_to_datetime
from pathlib import Path

ATOM_NS = "{http://www.w3.org/2005/Atom}"

HUBS = [
    {
        "name": "Reptile Genomics (root)",
        "html": "index.html",
        "feed": "feed.xml",
        "canonical": "https://hgleitao.github.io/reptile-genomics/",
        "feed_url": "https://hgleitao.github.io/reptile-genomics/feed.xml",
        "expected_nav": ["./", "amphibians/", "sex-chromosomes/"],
        "has_genomics_stat": True,
        "has_clades_stat": False,
        "check_clade_chips": False,  # General / other intentionally omitted from chips
    },
    {
        "name": "Amphibian Genomics",
        "html": "amphibians/index.html",
        "feed": "amphibians/feed.xml",
        "canonical": "https://hgleitao.github.io/reptile-genomics/amphibians/",
        "feed_url": "https://hgleitao.github.io/reptile-genomics/amphibians/feed.xml",
        "expected_nav": ["../", "./", "../sex-chromosomes/"],
        "has_genomics_stat": True,
        "has_clades_stat": False,
        "check_clade_chips": True,
    },
    {
        "name": "Sex Chromosome Evolution",
        "html": "sex-chromosomes/index.html",
        "feed": "sex-chromosomes/feed.xml",
        "canonical": "https://hgleitao.github.io/reptile-genomics/sex-chromosomes/",
        "feed_url": "https://hgleitao.github.io/reptile-genomics/sex-chromosomes/feed.xml",
        "expected_nav": ["../", "../amphibians/", "./"],
        "has_genomics_stat": False,
        "has_clades_stat": True,
        "check_clade_chips": True,
    },
]


class QARunner:
    def __init__(self, repo_root: Path, require_node: bool = False) -> None:
        self.root = repo_root
        self.require_node = require_node
        self.errors: list[str] = []
        self.warnings: list[str] = []
        self.checks_passed = 0

    def check(self, cond: bool, msg: str) -> None:
        if cond:
            self.checks_passed += 1
        else:
            self.errors.append(msg)

    def warn(self, msg: str) -> None:
        self.warnings.append(msg)

    def extract_items(self, html_text: str, hub_name: str) -> list[dict]:
        marker = "const ITEMS = "
        pos = html_text.find(marker)
        if pos == -1:
            self.errors.append(f"[{hub_name}] Missing `const ITEMS = [...]` declaration")
            return []
        try:
            items, _ = json.JSONDecoder().raw_decode(html_text, pos + len(marker))
        except json.JSONDecodeError as exc:
            self.errors.append(f"[{hub_name}] Invalid embedded ITEMS JSON: {exc}")
            return []
        self.check(isinstance(items, list) and len(items) > 0, f"[{hub_name}] Embedded ITEMS must be a non-empty list")
        return items if isinstance(items, list) else []

    def check_js_syntax(self, html_text: str, hub_name: str) -> None:
        node_bin = shutil.which("node")
        if not node_bin:
            if self.require_node:
                self.errors.append(f"[{hub_name}] Node.js required for JS syntax validation but not found")
            else:
                self.warn(f"[{hub_name}] Node.js not found; skipped JS syntax check")
            return
        scripts = re.findall(r"<script>(.*?)</script>", html_text, re.S)
        self.check(len(scripts) >= 1, f"[{hub_name}] Expected at least one inline <script> block")
        for idx, script in enumerate(scripts):
            with tempfile.NamedTemporaryFile("w", suffix=".js", encoding="utf-8", delete=True) as tmp:
                tmp.write(script)
                tmp.flush()
                proc = subprocess.run([node_bin, "--check", tmp.name], capture_output=True, text=True)
                self.check(
                    proc.returncode == 0,
                    f"[{hub_name}] JS syntax error in <script> #{idx + 1}: {proc.stderr.strip()}",
                )

    def resolve_local_href(self, html_path: Path, href: str) -> Path:
        clean = href.split("#", 1)[0].split("?", 1)[0]
        target = (html_path.parent / clean).resolve()
        if clean.endswith("/") or target.is_dir():
            return target / "index.html"
        return target

    def validate_hub(self, cfg: dict) -> None:
        name = cfg["name"]
        html_path = self.root / cfg["html"]
        feed_path = self.root / cfg["feed"]

        self.check(html_path.is_file(), f"[{name}] Missing HTML file: {cfg['html']}")
        self.check(feed_path.is_file(), f"[{name}] Missing RSS feed: {cfg['feed']}")
        if not html_path.is_file() or not feed_path.is_file():
            return

        htext = html_path.read_text(encoding="utf-8")

        # 1. HTML IDs & tab/panel wiring
        ids = re.findall(r'\bid="([^"]+)"', htext)
        dup_ids = sorted({x for x in ids if ids.count(x) > 1})
        self.check(not dup_ids, f"[{name}] Duplicate HTML IDs found: {dup_ids}")

        tabs = re.findall(r'class="tab[^"]*"[^>]*data-tab="([^"]+)"', htext)
        self.check(len(tabs) >= 3, f"[{name}] Expected at least 3 navigation tabs, found {tabs}")
        for tab in tabs:
            self.check(
                f'id="panel-{tab}"' in htext,
                f"[{name}] Tab `{tab}` has no matching `#panel-{tab}` section",
            )

        # 2. Cross-hub navigation & relative links
        nav_m = re.search(r'<nav class="series-nav"[^>]*>(.*?)</nav>', htext, re.S)
        self.check(nav_m is not None, f"[{name}] Missing `.series-nav` cross-hub navigation")
        if nav_m:
            nav_hrefs = re.findall(r'href="([^"]+)"', nav_m.group(1))
            self.check(
                nav_hrefs == cfg["expected_nav"],
                f"[{name}] Unexpected series-nav links: got {nav_hrefs}, expected {cfg['expected_nav']}",
            )
            self.check(
                'aria-current="page"' in nav_m.group(1),
                f"[{name}] Missing `aria-current=\"page\"` on active series-nav link",
            )

        # Validate all static relative hrefs outside <script>
        html_no_script = re.sub(r"<script>.*?</script>", "", htext, flags=re.S)
        for href in re.findall(r'href="([^"]+)"', html_no_script):
            if href.startswith(("http://", "https://", "#", "mailto:", "data:")):
                continue
            target = self.resolve_local_href(html_path, href)
            self.check(
                target.is_file(),
                f"[{name}] Broken relative link `{href}` -> expected {target}",
            )

        # 3. SEO, OpenGraph, canonical, RSS autodiscovery & accessibility baseline
        self.check(bool(re.search(r"<title>.+</title>", htext)), f"[{name}] Missing <title>")
        self.check(
            bool(re.search(r'<meta\s+name="description"\s+content="[^"]{20,}"', htext)),
            f"[{name}] Missing or too-short <meta name=\"description\">",
        )
        self.check(
            f'<link rel="canonical" href="{cfg["canonical"]}"' in htext,
            f"[{name}] Missing or mismatched canonical URL ({cfg['canonical']})",
        )
        for prop in ("og:title", "og:description", "og:url", "og:type"):
            self.check(
                f'property="{prop}"' in htext,
                f"[{name}] Missing OpenGraph tag `{prop}`",
            )
        self.check(
            'rel="alternate" type="application/rss+xml"' in htext and 'href="feed.xml"' in htext,
            f"[{name}] Missing RSS <link rel=\"alternate\"> autodiscovery tag",
        )
        self.check('aria-live="polite"' in htext, f"[{name}] Missing aria-live on result count")

        # 4. Interactive clickable bar-row & JS syntax checks
        if "bar-row clickable" in htext:
            self.check(
                bool(re.search(r"querySelectorAll\([^)]*bar-row\.clickable", htext)),
                f"[{name}] DOM has `.bar-row.clickable` elements without a JS click listener",
            )
        self.check_js_syntax(htext, name)

        # 5. Embedded ITEMS JSON integrity
        items = self.extract_items(htext, name)
        if not items:
            return

        self.check(
            all("</script" not in json.dumps(it).lower() for it in items),
            f"[{name}] Found unsafe `</script` sequence inside embedded ITEMS JSON",
        )
        missing_title = sum(1 for it in items if not (it.get("title") or "").strip())
        bad_url = [
            it.get("url")
            for it in items
            if not re.match(r"^https?://\S+$", (it.get("url") or "").strip())
        ]
        bad_date = [
            it.get("publication_date")
            for it in items
            if not re.match(r"^\d{4}(-\d{2}(-\d{2})?)?$", (it.get("publication_date") or "").strip())
        ]
        dup_dois = [
            doi
            for doi, cnt in Counter(
                (it.get("doi") or "").strip().lower() for it in items if (it.get("doi") or "").strip()
            ).items()
            if cnt > 1
        ]
        self.check(missing_title == 0, f"[{name}] {missing_title} item(s) missing title")
        self.check(not bad_url, f"[{name}] {len(bad_url)} item(s) with invalid URL: {bad_url[:3]}")
        self.check(not bad_date, f"[{name}] {len(bad_date)} item(s) with malformed date: {bad_date[:3]}")
        self.check(not dup_dois, f"[{name}] Duplicate DOIs in ITEMS: {dup_dois[:5]}")

        # 6. Stat strip consistency with ITEMS
        non_repo = [it for it in items if it.get("kind", "paper") != "repository"]
        preprints = [it for it in non_repo if it.get("kind") == "preprint"]
        genomics = [it for it in non_repo if "Genomics" in (it.get("tags") or [])]
        venues = {it.get("venue") for it in non_repo if it.get("venue")}
        clades = {c for it in non_repo for c in (it.get("clades") or [])}

        stat_pairs = dict(
            (lbl.replace("&amp;", "&").strip(), int(num.replace(",", "")))
            for num, lbl in re.findall(
                r'<div class="stat"><div class="num">([\d,]+)</div><div class="lbl">([^<]+)</div></div>',
                htext,
            )
        )
        self.check(
            stat_pairs.get("Papers & preprints") == len(non_repo),
            f"[{name}] Stat `Papers & preprints` ({stat_pairs.get('Papers & preprints')}) != computed ({len(non_repo)})",
        )
        self.check(
            stat_pairs.get("Preprints") == len(preprints),
            f"[{name}] Stat `Preprints` ({stat_pairs.get('Preprints')}) != computed ({len(preprints)})",
        )
        self.check(
            stat_pairs.get("Journals & venues") == len(venues),
            f"[{name}] Stat `Journals & venues` ({stat_pairs.get('Journals & venues')}) != computed ({len(venues)})",
        )
        if cfg["has_genomics_stat"]:
            self.check(
                stat_pairs.get("Genomics") == len(genomics),
                f"[{name}] Stat `Genomics` ({stat_pairs.get('Genomics')}) != computed ({len(genomics)})",
            )
        if cfg["has_clades_stat"]:
            self.check(
                stat_pairs.get("Clades covered") == len(clades),
                f"[{name}] Stat `Clades covered` ({stat_pairs.get('Clades covered')}) != computed ({len(clades)})",
            )

        if cfg["check_clade_chips"]:
            chips = set(re.findall(r'class="chip[^"]*"\s+data-c="([^"]+)"', htext))
            missing_chips = sorted(clades - chips)
            self.check(
                not missing_chips,
                f"[{name}] Clades present in ITEMS missing from filter chips: {missing_chips}",
            )

        # 7. RSS 2.0 feed validation
        self.validate_feed(feed_path, cfg, non_repo)

    def validate_feed(self, feed_path: Path, cfg: dict, non_repo_items: list[dict]) -> None:
        name = cfg["name"]
        try:
            root = ET.fromstring(feed_path.read_text(encoding="utf-8"))
        except ET.ParseError as exc:
            self.errors.append(f"[{name}] RSS XML parse error in {cfg['feed']}: {exc}")
            return

        self.check(root.tag == "rss" and root.attrib.get("version") == "2.0", f"[{name}] Root must be <rss version=\"2.0\">")
        channel = root.find("channel")
        self.check(channel is not None, f"[{name}] RSS missing <channel>")
        if channel is None:
            return

        for tag in ("title", "link", "description", "lastBuildDate"):
            val = (channel.findtext(tag) or "").strip()
            self.check(bool(val), f"[{name}] RSS <channel> missing <{tag}>")

        self.check(
            (channel.findtext("link") or "").strip() == cfg["canonical"],
            f"[{name}] RSS <channel><link> mismatch: expected {cfg['canonical']}",
        )

        atom_link = channel.find(f"{ATOM_NS}link")
        self.check(
            atom_link is not None and atom_link.attrib.get("href") == cfg["feed_url"] and atom_link.attrib.get("rel") == "self",
            f"[{name}] RSS missing valid <atom:link rel=\"self\" href=\"{cfg['feed_url']}\">",
        )

        last_build = (channel.findtext("lastBuildDate") or "").strip()
        if last_build:
            try:
                parsedate_to_datetime(last_build)
                self.checks_passed += 1
            except Exception as exc:
                self.errors.append(f"[{name}] Invalid RSS <lastBuildDate> `{last_build}`: {exc}")

        fitems = channel.findall("item")
        self.check(len(fitems) > 0, f"[{name}] RSS feed has 0 <item> entries")

        guids: list[str] = []
        feed_urls: list[str] = []
        for idx, el in enumerate(fitems, 1):
            title = (el.findtext("title") or "").strip()
            link = (el.findtext("link") or "").strip()
            guid = (el.findtext("guid") or "").strip()
            desc = (el.findtext("description") or "").strip()
            pub_date = (el.findtext("pubDate") or "").strip()

            self.check(bool(title), f"[{name}] RSS item #{idx} missing <title>")
            self.check(bool(re.match(r"^https?://\S+$", link)), f"[{name}] RSS item #{idx} invalid <link>: {link!r}")
            self.check(bool(guid), f"[{name}] RSS item #{idx} missing <guid>")
            self.check(bool(desc), f"[{name}] RSS item #{idx} missing <description>")
            try:
                parsedate_to_datetime(pub_date)
                self.checks_passed += 1
            except Exception as exc:
                self.errors.append(f"[{name}] RSS item #{idx} invalid RFC 822 <pubDate> `{pub_date}`: {exc}")

            guids.append(guid)
            feed_urls.append(link)

        dup_guids = [g for g, c in Counter(guids).items() if g and c > 1]
        self.check(not dup_guids, f"[{name}] Duplicate RSS <guid> values: {dup_guids[:5]}")

        expected_urls = [it["url"] for it in non_repo_items[: len(feed_urls)]]
        self.check(
            feed_urls == expected_urls,
            f"[{name}] RSS top {len(feed_urls)} links out of sync with HTML ITEMS",
        )

    def validate_markdown_reports(self) -> None:
        for rel in ("README.md", "COVERAGE_REPORT.md", "WEEKLY_DIGEST.md"):
            p = self.root / rel
            self.check(p.is_file(), f"[Reports] Missing required markdown file: {rel}")
            if not p.is_file():
                continue
            text = p.read_text(encoding="utf-8")
            self.check(len(text.strip()) > 50, f"[Reports] {rel} appears empty or truncated")
            # Check relative markdown links
            for target in re.findall(r"\[[^\]]+\]\(([^)]+)\)", text):
                if target.startswith(("http://", "https://", "#", "mailto:")):
                    continue
                resolved = (p.parent / target.split("#", 1)[0]).resolve()
                self.check(resolved.exists(), f"[Reports] Broken relative link in {rel}: `{target}`")

    def run(self) -> int:
        for cfg in HUBS:
            self.validate_hub(cfg)
        self.validate_markdown_reports()

        print(f"Site QA complete: {self.checks_passed} checks passed, {len(self.warnings)} warning(s), {len(self.errors)} error(s).")
        for w in self.warnings:
            print(f"  WARN: {w}")
        for e in self.errors:
            print(f"  FAIL: {e}")
        return 0 if not self.errors else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate reptile-genomics static hubs and RSS feeds.")
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1], help="Repository root directory")
    parser.add_argument("--require-node", action="store_true", help="Fail if Node.js is unavailable for JS syntax checks")
    args = parser.parse_args()
    return QARunner(args.root.resolve(), require_node=args.require_node).run()


if __name__ == "__main__":
    sys.exit(main())
