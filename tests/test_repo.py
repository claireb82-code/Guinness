"""Repository hygiene: things that should never be committed, and names that should not drift."""

import os
import re
import shutil
import subprocess
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@unittest.skipUnless(shutil.which("git") and os.path.isdir(os.path.join(ROOT, ".git")), "needs a git checkout")
class TrackedFilesTests(unittest.TestCase):
    def test_regression_no_file_that_gitignore_excludes_is_tracked(self):
        """swiss_website_scan_audit.json (22,000 lines) was committed before it was ignored, and kept bloating diffs."""
        out = subprocess.run(["git", "ls-files", "-ci", "--exclude-standard"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
        self.assertEqual(out.split(), [])


class CiWorkflowTests(unittest.TestCase):
    def test_regression_the_browser_job_cannot_hang_for_ten_minutes_on_unreachable_package_mirrors(self):
        """`playwright install --with-deps` runs apt, which retried for ten minutes and failed the job when the runner could not
        reach Ubuntu's mirrors, before any test ran (PR runs on 2026-11-11). System packages are now a time-boxed best effort."""
        with open(os.path.join(ROOT, ".github", "workflows", "test.yml"), encoding="utf-8") as f:
            text = f.read()
        self.assertNotIn("--with-deps", text)
        self.assertRegex(text, r"timeout \d+ npx playwright install-deps chromium \|\|")
        self.assertIn("npx playwright install chromium", text)
        self.assertLess(text.index("install-deps"), text.index("npm run test:e2e"))


class DependencyTests(unittest.TestCase):
    """package-lock.json is committed so a build today installs the same JavaScript packages as the one that passed CI."""

    def lock(self):
        with open(os.path.join(ROOT, "package-lock.json"), encoding="utf-8") as f:
            return __import__("json").load(f)

    def package(self):
        with open(os.path.join(ROOT, "package.json"), encoding="utf-8") as f:
            return __import__("json").load(f)

    def test_the_lockfile_exists_and_matches_package_json(self):
        root = self.lock()["packages"][""]
        pkg = self.package()
        self.assertEqual(root.get("dependencies"), pkg.get("dependencies"))
        self.assertEqual(root.get("devDependencies"), pkg.get("devDependencies"))

    def test_the_lockfile_is_not_git_ignored(self):
        with open(os.path.join(ROOT, ".gitignore"), encoding="utf-8") as f:
            self.assertNotRegex(f.read(), r"(?m)^/?package-lock\.json")

    def test_every_locked_package_comes_from_the_registry_with_a_checksum(self):
        for name, info in self.lock()["packages"].items():
            if name == "" or info.get("link"):
                continue
            self.assertTrue(info.get("resolved", "").startswith("https://registry.npmjs.org/"), name)
            self.assertTrue(info.get("integrity", "").startswith("sha"), name)

    def test_ci_installs_exactly_what_the_lockfile_says(self):
        with open(os.path.join(ROOT, ".github", "workflows", "test.yml"), encoding="utf-8") as f:
            text = f.read()
        self.assertEqual(text.count("npm ci"), 2, "both jobs should install with npm ci")
        self.assertNotRegex(text, r"npm install --no-audit")


class CrawlWorkflowTests(unittest.TestCase):
    """The monthly crawl opens a pull request with a summary. A pull request made with the workflow's own token does not start the
    test workflow by itself, so the crawl starts it explicitly (hence workflow_dispatch and actions: write)."""

    def read(self, name):
        with open(os.path.join(ROOT, ".github", "workflows", name), encoding="utf-8") as f:
            return f.read()

    def test_crawl_opens_a_pull_request_with_the_summary(self):
        text = self.read("crawl.yml")
        self.assertRegex(text, r"pull-requests:\s*write")
        self.assertRegex(text, r"actions:\s*write")
        self.assertIn("scripts/crawl_summary.py", text)
        self.assertRegex(text, r"repos/\$GITHUB_REPOSITORY/pulls")
        self.assertNotIn("does NOT open the pull request", text)

    def test_a_failed_pull_request_does_not_lose_the_pushed_branch(self):
        """If the repository forbids Actions from creating pull requests the branch must stay and the run must still succeed."""
        text = self.read("crawl.yml")
        step = text[text.index("Open a pull request"):]
        self.assertIn("continue-on-error: true", step)
        self.assertLess(text.index("git push origin"), text.index("Open a pull request"))

    def test_regression_the_crawl_branch_is_built_on_the_latest_main_so_it_never_touches_workflow_files(self):
        """The 2026-12-08 crawl ran for 44 minutes, then GitHub refused to publish it: 'refusing to allow a GitHub App to create or update
        workflow .github/workflows/test.yml without workflows permission'. main had moved on (a merged pull request changed test.yml) while the
        crawl ran, so a branch built on the old checkout differed from main in a workflow file. The branch must be main's current tip plus
        only the results file."""
        text = self.read("crawl.yml")
        push = text[text.index("Push the result to a branch"):]
        self.assertIn("git fetch", push)
        self.assertRegex(push, r'git checkout -q -f -B "\$BRANCH" origin/main')
        self.assertLess(push.index("git fetch"), push.index('git checkout -q -f -B "$BRANCH" origin/main'))
        self.assertLess(push.index('git checkout -q -f -B "$BRANCH" origin/main'), push.index("git commit"))
        self.assertNotRegex(push, r'git checkout -b "\$BRANCH"')

    def test_regression_the_result_is_kept_as_an_artifact_before_publishing(self):
        """The hour-long crawl's output was lost when publishing failed; keep it where it can be downloaded."""
        text = self.read("crawl.yml")
        self.assertIn("actions/upload-artifact@", text)
        self.assertLess(text.index("actions/upload-artifact@"), text.index("Push the result to a branch"))
        self.assertGreater(text.index("actions/upload-artifact@"), text.index("Check the result before publishing it"))

    def test_the_test_workflow_can_be_started_for_the_crawl_branch(self):
        self.assertRegex(self.read("test.yml"), r"(?m)^\s+workflow_dispatch:")
        self.assertRegex(self.read("crawl.yml"), r"gh workflow run test\.yml --ref")

    def test_a_suspicious_crawl_opens_a_draft(self):
        self.assertRegex(self.read("crawl.yml"), r"draft")


class NamingTests(unittest.TestCase):
    def source_files(self):
        for base in ("app_server.py", "guard.py", "overpass.py", "evidence.py", "geocode.py", "storage.py", "api", "src", "public", "scripts"):
            path = os.path.join(ROOT, base)
            if os.path.isfile(path):
                yield path
            else:
                for dirpath, _dirs, files in os.walk(path):
                    for name in files:
                        if name.endswith((".py", ".js", ".jsx", ".html")):
                            yield os.path.join(dirpath, name)

    def test_regression_the_old_product_name_is_gone(self):
        """The code used three names (StoutScout, Guinness Finder, Guinness Guide). Only the saved-key storage name is kept,
        because renaming it would make browsers forget a visitor's saved Google key."""
        offenders = []
        for path in self.source_files():
            text = open(path, encoding="utf-8").read()
            text = text.replace("stoutscout_gmaps_key", "")
            if re.search(r"stoutscout", text, re.I):
                offenders.append(os.path.relpath(path, ROOT))
        self.assertEqual(offenders, [])

    def test_regression_city_fallbacks_name_cities_that_exist(self):
        """App.jsx fell back to DEFAULT_CITIES.dublin, which does not exist (an undefined map centre)."""
        text = open(os.path.join(ROOT, "src", "App.jsx"), encoding="utf-8").read()
        defined = set(re.findall(r"^  (\w+): \{ id: '", text, re.M))
        used = set(re.findall(r"DEFAULT_CITIES\.(\w+)", text))
        self.assertTrue(defined, "could not read DEFAULT_CITIES")
        self.assertEqual(used - defined, set())

    def test_the_ui_does_not_mention_other_countries(self):
        text = open(os.path.join(ROOT, "src", "components", "ApiKeyModal.jsx"), encoding="utf-8").read()
        self.assertNotRegex(text, r"Dublin|London|NYC|Chicago")


if __name__ == "__main__":
    unittest.main()


class EnvFileTests(unittest.TestCase):
    """The Node server used to read .env (dotenv); the Python server now does it itself."""

    def write(self, text):
        import tempfile

        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        path = os.path.join(d, ".env")
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        return path

    def test_reads_values_and_skips_comments_blanks_and_empty_values(self):
        import app_server

        env = {}
        path = self.write("# comment\n\nGOOGLE_MAPS_BROWSER_KEY=abc\nGOOGLE_PLACES_API_KEY=\nPORT = 3001\nQUOTED=\"hello world\"\nSINGLE='x'\nnot a line\n")
        names = app_server.load_env_file(path, env)
        self.assertEqual(env, {"GOOGLE_MAPS_BROWSER_KEY": "abc", "PORT": "3001", "QUOTED": "hello world", "SINGLE": "x"})
        self.assertEqual(sorted(names), sorted(env))

    def test_existing_environment_variables_win(self):
        import app_server

        env = {"PORT": "4000"}
        app_server.load_env_file(self.write("PORT=3001\nOTHER=1\n"), env)
        self.assertEqual(env, {"PORT": "4000", "OTHER": "1"})

    def test_a_missing_file_is_fine(self):
        import app_server

        self.assertEqual(app_server.load_env_file("/nonexistent/.env", {}), [])


class NoSecondServerTests(unittest.TestCase):
    def test_the_python_server_is_the_only_api_server(self):
        """There used to be a second, Express copy of the API that nothing deployed; every change had to be made twice."""
        import json

        self.assertFalse(os.path.exists(os.path.join(ROOT, "server", "index.js")))
        deps = json.load(open(os.path.join(ROOT, "package.json"), encoding="utf-8"))["dependencies"]
        self.assertEqual(set(deps) & {"express", "cors", "cheerio", "dotenv"}, set())
        scripts = json.load(open(os.path.join(ROOT, "package.json"), encoding="utf-8"))["scripts"]
        self.assertEqual(scripts["start"], "python3 app_server.py")


class NoPintScoreTests(unittest.TestCase):
    def test_the_pint_score_is_gone_from_the_code(self):
        """The 1-5 pint score was removed. app_server.py keeps one defensive mention (it strips old data)."""
        allowed = {"app_server.py": 3}  # drop_pint_score() (2) and the recentReports filter (1)
        offenders = {}
        for base in ("app_server.py", "guard.py", "evidence.py", "src", "public", "scripts"):
            path = os.path.join(ROOT, base)
            files = [path] if os.path.isfile(path) else [os.path.join(d, f) for d, _s, fs in os.walk(path) for f in fs if f.endswith((".py", ".js", ".jsx", ".html"))]
            for f in files:
                n = len(re.findall(r"pintRating|avgPintRating|Pint Score|rep-rating", open(f, encoding="utf-8").read()))
                if n > allowed.get(os.path.relpath(f, ROOT), 0):
                    offenders[os.path.relpath(f, ROOT)] = n
        self.assertEqual(offenders, {})
