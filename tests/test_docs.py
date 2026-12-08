"""The documentation is split into README.md (overview), docs/ (details) and CLAUDE.md (for AI assistants). Nothing may be lost in the split
and every link between the files must work."""

import glob
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LINK = re.compile(r"(?<!\!)\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
DOCS = ("features", "deploying", "evidence", "security", "testing", "crawler", "api", "structure")


def read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


def md_files():
    out = [p for p in ("README.md", "CLAUDE.md", "scripts/README.md") if os.path.exists(os.path.join(ROOT, p))]
    return out + sorted(os.path.relpath(p, ROOT) for p in glob.glob(os.path.join(ROOT, "docs", "*.md")))


def slug(heading):
    """GitHub's anchor for a heading: lower case, punctuation dropped, spaces to hyphens."""
    text = re.sub(r"[`*_]", "", heading.strip().lower())
    text = re.sub(r"[^\w\- ]", "", text, flags=re.UNICODE)
    return text.replace(" ", "-")


def anchors(rel):
    out = set()
    in_code = False
    for line in read(rel).splitlines():
        if line.startswith("```"):
            in_code = not in_code
        m = None if in_code else re.match(r"#{1,6}\s+(.*)", line)
        if m:
            out.add(slug(m.group(1)))
    return out


class LinkTests(unittest.TestCase):
    def test_every_relative_link_and_anchor_resolves(self):
        problems = []
        for rel in md_files():
            in_code = False
            for n, line in enumerate(read(rel).splitlines(), 1):
                if line.startswith("```"):
                    in_code = not in_code
                if in_code:
                    continue
                for target in LINK.findall(line):
                    if re.match(r"(https?:|mailto:)", target):
                        continue
                    path, _, frag = target.partition("#")
                    dest = os.path.normpath(os.path.join(os.path.dirname(os.path.join(ROOT, rel)), path)) if path else os.path.join(ROOT, rel)
                    if not os.path.exists(dest):
                        problems.append(f"{rel}:{n} -> {target} (no such file)")
                    elif frag and dest.endswith(".md") and frag not in anchors(os.path.relpath(dest, ROOT)):
                        problems.append(f"{rel}:{n} -> {target} (no such heading)")
        self.assertEqual(problems, [])


class SplitTests(unittest.TestCase):
    def test_the_readme_is_a_short_overview_that_points_at_every_doc(self):
        text = read("README.md")
        self.assertLessEqual(len(text.splitlines()), 120)
        for name in DOCS:
            self.assertIn(f"docs/{name}.md", text, f"README.md does not link docs/{name}.md")

    def test_every_doc_exists_and_is_not_empty(self):
        for name in DOCS:
            self.assertGreater(len(read(f"docs/{name}.md").strip()), 200, name)

    def test_claude_md_exists_and_points_at_the_docs(self):
        text = read("CLAUDE.md")
        for name in ("evidence", "deploying", "testing"):
            self.assertIn(f"docs/{name}.md", text)
        self.assertRegex(text, r"(?i)tests? first")
        self.assertRegex(text, r"(?i)never.*\bmain\b|\bmain\b.*never")

    def test_regression_no_section_of_the_old_readme_was_lost(self):
        """Every heading the single README had must still exist somewhere in README.md or docs/ (moved, not dropped)."""
        text = "\n".join(read(p) for p in md_files() if p != "scripts/README.md")
        for heading in (
            "Key Features", "Three-Pillar Guinness Verification Engine", "Nationwide Swiss Coverage & Interactive Map", "Quick Start", "Run it locally",
            "Deploying to Vercel", "Before you go live", "Alerts when a visitor says no Guinness", "Adding a venue: where it is placed",
            "What visitors see, and the owner-only controls", "How the app labels its evidence", "Live area scans and the public Overpass servers",
            "Where venue websites come from (OpenStreetMap + Overture Maps)", "Checking that a git push really went live", "Security Notes", "Testing",
            "Nationwide Switzerland Crawler & Google Maps Venue Checker", "Finding more venues: the website crawl", "Google place IDs (one-off, manual)",
            "REST API Endpoints", "Project Structure", "Contributing",
        ):
            self.assertRegex(text, r"(?m)^#{1,6}\s+(?:\d+\.\s+)?" + re.escape(heading), heading)

    def test_the_server_message_names_the_file_that_now_holds_the_instructions(self):
        self.assertIn("docs/deploying.md", read("app_server.py"))


if __name__ == "__main__":
    unittest.main()
