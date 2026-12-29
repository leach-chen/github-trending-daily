"""Offline integration tests. All file writes use independent TemporaryDirectory roots."""
from __future__ import annotations

import base64
from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import add_collection as collect
from common import APIError, GitHub, TaskError, markdown, request, write_local
import update_trending as trending

NOW = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)


def html_row(name="owner/one", period="today", optional=True):
    extra = f'<p>Original | description &lt;tag&gt;</p><span itemprop="programmingLanguage">Python</span><a href="/{name}/stargazers">1,234</a><span>23 stars {period}</span>' if optional else ""
    return f'<article class="Box-row"><h2><a href="/{name}">{name.replace("/", " / ")}</a></h2>{extra}</article>'


def form(url="https://github.com/owner/one", category="通用工具", description="_No response_", notes="_No response_"):
    return f"### 仓库链接\n\n{url}\n\n### 分类\n\n{category}\n\n### 功能说明\n\n{description}\n\n### 个人备注\n\n{notes}"


def repository(name="owner/one", repo_id=101, description="Original description"):
    return {"id": repo_id, "full_name": name, "html_url": "https://github.com/" + name, "private": False, "description": description}


def collection_table(content, category="通用工具"):
    return collect.inspect_sections(content)[1][category].table


def empty_collection():
    parts = ["# Test collections\n\nManual introduction.\n\n"]
    for category, section_id in collect.CATEGORIES.items():
        parts.append(f"## {category}\n\nManual {category} description.\n\n<!-- COLLECTION:{section_id}:START -->\n\n| 名称 | 链接 | Stars | 功能说明 | 个人备注 |\n| --- | --- | --- | --- | --- |\n\n<!-- COLLECTION:{section_id}:END -->\n\n")
    parts.append("Manual footer.\n")
    return "".join(parts).encode()


class MemoryGitHub(GitHub):
    """Use real publish()/process(), simulated server refs, and an isolated working root."""
    def __init__(self, root):
        super().__init__("me/github-trending-daily", "test-token")
        self.root = root
        self.head = "head0"
        self.versions = {"tree0": self.files()}
        self.tree_sha = "tree0"
        self.blobs, self.trees, self.commits = {}, {}, {}
        self.patch_hook = None
        self.reject_ref = False
        self.close_fail = False
        self.ref_calls = 0
        self.repos = {"owner/one": repository(), "owner/two": repository("owner/two", 102)}
        self.permissions = {"writer": "write", "editor": "maintain", "reader": "read"}
        self.issue = {"number": 1, "body": form(), "title": "[收藏] example", "state": "open", "updated_at": "t0", "user": {"login": "writer", "id": 1, "type": "User"}}
        self.comments = []
        self.repo_calls = []

    def files(self):
        return {p.relative_to(self.root).as_posix(): p.read_bytes() for p in self.root.rglob("*") if p.is_file()}

    def snapshot(self, allowed):
        return "main", self.head, self.tree_sha, {p: b for p, b in self.files().items() if allowed(p)}

    def external_update(self, changes):
        write_local(self.root, changes)
        self.head += "x"
        self.tree_sha = "tree-" + self.head
        self.versions[self.tree_sha] = self.files()

    def api(self, path, method="GET", data=None):
        if path == self.base:
            return {"default_branch": "main"}
        if path == self.base + "/git/ref/heads/main":
            return {"object": {"sha": self.head}}
        if path == self.base + "/git/blobs" and method == "POST":
            sha = "blob" + str(len(self.blobs))
            self.blobs[sha] = base64.b64decode(data["content"])
            return {"sha": sha}
        if path == self.base + "/git/trees" and method == "POST":
            sha = "newtree" + str(len(self.trees))
            files = self.versions[data["base_tree"]].copy()
            for entry in data["tree"]:
                files[entry["path"]] = self.blobs[entry["sha"]]
            self.trees[sha] = files
            return {"sha": sha}
        if path == self.base + "/git/commits" and method == "POST":
            sha = "commit" + str(len(self.commits))
            self.commits[sha] = deepcopy(data)
            return {"sha": sha}
        if path == self.base + "/git/refs/heads/main" and method == "PATCH":
            self.ref_calls += 1
            if self.patch_hook:
                hook, self.patch_hook = self.patch_hook, None
                hook()
            commit = self.commits[data["sha"]]
            assert data["force"] is False
            if self.reject_ref or commit["parents"] != [self.head]:
                raise APIError(422, "reference conflict")
            files = self.trees[commit["tree"]]
            write_local(self.root, files)
            self.head, self.tree_sha = data["sha"], commit["tree"]
            self.versions[self.tree_sha] = files
            return {"object": {"sha": self.head}}
        if "/collaborators/" in path:
            login = path.split("/collaborators/")[1].split("/")[0]
            return {"permission": self.permissions.get(login, "read")}
        if path == self.base + "/issues/1":
            if method == "PATCH":
                if self.close_fail:
                    raise APIError(403, "close denied")
                self.issue.update(data)
            return deepcopy(self.issue)
        if path.startswith(self.base + "/issues/1/comments"):
            if method == "POST":
                self.comments.append({"body": data["body"], "user": {"login": "github-actions[bot]"}})
                self.issue["updated_at"] += "+comment"
                return self.comments[-1]
            return deepcopy(self.comments)
        if path.startswith("/repos/"):
            name = path[len("/repos/"):]
            self.repo_calls.append(name)
            if name not in self.repos:
                raise APIError(404, "仓库不存在。")
            return deepcopy(self.repos[name])
        raise AssertionError((path, method, data))

    def event(self, actor="editor", action="opened"):
        return {"action": action, "repository": {"full_name": self.repository}, "issue": deepcopy(self.issue), "sender": {"login": actor, "type": "User", "id": 2}, "changes": {"body": {"from": "old"}}}


class IsolatedTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.readme = ("手动开头\r\n" + trending.START + "\r\n旧数据\r\n" + trending.END + "\r\n手动结尾\r\n").encode()
        files = {"README.md": self.readme, "SETUP.md": b"manual setup\n", "trending/data/latest.json": b"OLD DATA"}
        files[collect.COLLECTION_FILE] = empty_collection()
        write_local(self.root, files)
        self.gh = MemoryGitHub(self.root)

    def builder(self, files):
        repos = trending.parse_trending(html_row() + html_row("owner/two"))
        return trending.build_outputs(files, repos, "daily", "", 25, 1, NOW)


class TrendingTests(IsolatedTest):
    def test_order_dedup_limits_and_optional_fields(self):
        html = html_row("b/two") + html_row("a/one", optional=False) + html_row("b/two") + html_row("c/three")
        repos = trending.parse_trending(html, limit=2)
        self.assertEqual([r["name"] for r in repos], ["b/two", "a/one"])
        self.assertEqual([r["rank"] for r in repos], [1, 2])
        self.assertEqual(repos[0]["total_stars"], "1,234")
        self.assertIsNone(repos[1]["language"])
        self.assertIn("| — |", trending.table(repos, "daily"))

    def test_bad_html_or_critical_fields(self):
        for html in ("<h1>Sign in</h1>", html_row().replace('/owner/one"', '/bad"', 1), html_row().replace("1,234", "bad"), html_row().replace("owner / one", "wrong / name"), html_row(period="this week")):
            with self.subTest(html=html), self.assertRaises(TaskError):
                trending.parse_trending(html)

    def test_period_titles_language_and_quantity(self):
        for period, labels in trending.PERIODS.items():
            repos = trending.parse_trending(html_row(period=labels[2]), period)
            outputs = trending.build_outputs({"README.md": self.readme}, repos, period, "python", 25, 10, NOW)
            self.assertIn(labels[0], outputs["README.md"].decode())
            self.assertIn(labels[1] + "新增 Stars", outputs["trending/README.md"].decode())
            data = json.loads(outputs["trending/data/latest.json"])
            self.assertEqual(len(data["repositories"]), 1)
            self.assertEqual(data["source"], f"https://github.com/trending/python?since={period}")

    def test_readme_preserves_bytes_and_relative_links(self):
        outputs = self.builder({"README.md": self.readme})
        before, after = self.readme.split(trending.START.encode())[0], self.readme.split(trending.END.encode())[1]
        self.assertTrue(outputs["README.md"].startswith(before + trending.START.encode()))
        self.assertTrue(outputs["README.md"].endswith(trending.END.encode() + after))
        self.assertIn(b"(../README.md)", outputs["trending/README.md"])
        self.assertIn(b"(history/)", outputs["trending/README.md"])
        self.assertIn(b"(../../README.md)", outputs["trending/history/2026-01.md"])
        self.assertIn(b"(../README.md)", outputs["trending/history/2026-01.md"])
        home = outputs["README.md"].decode()
        self.assertIn("owner/one", home)
        self.assertNotIn("owner/two", home)
        self.assertEqual(json.loads(outputs["trending/data/latest.json"])["date"], "2026-01-02")

    def test_dynamic_stars_separate_from_snapshots_in_all_views(self):
        outputs = self.builder({"README.md": self.readme})
        badge = "[![Stars](https://img.shields.io/github/stars/owner/one)](https://github.com/owner/one/stargazers)"
        for path in ("README.md", "trending/README.md", "trending/history/2026-01.md"):
            with self.subTest(path=path):
                text = outputs[path].decode()
                self.assertIn("| 累计 Stars（抓取时） | 今日新增 Stars | 动态 Stars |", text)
                self.assertIn("| 1,234 | 23 | " + badge + " |", text)
                self.assertIn("不保证实时", text)
                self.assertIn("徽章加载慢或不可用", text)
        data = json.loads(outputs["trending/data/latest.json"])
        self.assertEqual(data["updated_at"], "2026-01-02T03:04:05Z")
        self.assertEqual(data["repositories"][0]["total_stars"], "1,234")
        self.assertEqual(data["repositories"][0]["period_stars"], "23")
        self.assertNotIn("img.shields.io", outputs["trending/data/latest.json"].decode())

    def test_badge_does_not_require_network_or_snapshot_count(self):
        repos = trending.parse_trending(html_row(optional=False))
        with patch.object(trending, "request", side_effect=AssertionError("Rendering must not fetch badges")):
            text = trending.table(repos, "daily")
        self.assertIn("| — | — | [![Stars]", text)
        self.assertIn("https://img.shields.io/github/stars/owner/one)", text)
        # The original six fields stay intact; the badge adds one seventh cell.
        self.assertEqual(len(text.splitlines()[0].split("|")) - 2, 7)
        self.assertIsNone(repos[0]["total_stars"])

    def test_consecutive_days_and_rerun(self):
        files = {"README.md": self.readme}
        def render(day, names, language=""):
            repos = trending.parse_trending("".join(html_row(name) for name in names))
            return trending.build_outputs(files, repos, "daily", language, 25, 1, NOW.replace(day=day))
        files.update(render(1, ["Org/Old"]))
        second = render(2, ["org/old", "org/new"])
        self.assertNotIn(b"org/old", second["README.md"])
        self.assertIn(b"| 2 | [org/new]", second["README.md"])
        files.update(second)
        self.assertEqual(render(2, ["org/old", "org/new"]), second)
        third = render(3, ["org/old", "org/new"])
        data = json.loads(third["trending/data/latest.json"])
        self.assertEqual(data["repositories"], [])
        self.assertEqual(len(data["returning_repositories"]), 2)
        self.assertIn("连续上榜", third["README.md"].decode())
        self.assertIn(b"org/old", render(3, ["org/old"], "python")["README.md"])
        files["trending/history/2026-01.md"] = b"broken"
        with self.assertRaises(TaskError):
            render(3, ["org/new"])

    def test_home_supplements_skip_previous_and_cross_period_duplicates(self):
        files = {"README.md": self.readme}
        def rows(*names):
            return trending.parse_trending("".join(html_row(n) for n in names))
        files.update(trending.build_outputs(files, rows("o/old"), "daily", "", 25, 3, NOW))
        pool = {"weekly": rows("o/old", "o/new", "o/week"), "monthly": rows("O/Week", "o/month")}
        out = trending.build_outputs(files, rows("o/new", "o/old"), "daily", "", 25, 3, NOW.replace(day=3), pool.get)
        home = out["README.md"].decode()
        self.assertNotIn("o/old", home)
        self.assertIn("本周新增 Stars", home)
        self.assertIn("本月新增 Stars", home)
        self.assertEqual(home.count("img.shields.io"), 3)
        data = json.loads(out["trending/data/latest.json"])
        self.assertEqual([r["name"] for r in data["homepage_supplements"]], ["o/week", "o/month"])
        files.update(out)
        tomorrow = trending.build_outputs(files, rows("o/next"), "daily", "", 25, 3, NOW.replace(day=4), pool.get)
        self.assertNotIn(b"o/week", tomorrow["README.md"])
        self.assertNotIn(b"o/month", tomorrow["README.md"])

    def test_monthly_archive_rollover_and_replacement(self):
        files = {"README.md": self.readme}
        def run(day, name):
            out = trending.build_outputs(files, trending.parse_trending(html_row(name)), "daily", "", 25, 10, day)
            files.update(out)
            return out
        last = NOW.replace(day=31)
        first = NOW.replace(month=2, day=1)
        jan = run(last, "a/old")["trending/history/2026-01.md"]
        feb = run(first, "a/old")
        self.assertEqual(json.loads(feb["trending/data/latest.json"])["repositories"], [])
        self.assertNotIn("trending/history/2026-01.md", feb)
        run(first.replace(day=2), "a/next")
        out = run(first.replace(day=2), "a/replacement")
        page = out["trending/history/2026-02.md"].decode()
        self.assertEqual(page.count("## 2026-02-02"), 1)
        self.assertLess(page.index("## 2026-02-02"), page.index("## 2026-02-01"))
        self.assertIn("(#2026-02-01)", page)
        self.assertIn("a/old", page)
        self.assertNotIn("a/next", page)
        self.assertIn("a/replacement", page)
        self.assertEqual(files["trending/history/2026-01.md"], jan)

    def test_marker_errors_write_nothing(self):
        cases = [None, b"no markers", (trending.START * 2 + trending.END).encode(), (trending.END + trending.START).encode(), (trending.START + trending.END * 2).encode()]
        for content in cases:
            with self.subTest(content=content):
                target = self.root / "README.md"
                if content is None:
                    target.unlink(missing_ok=True)
                else:
                    target.write_bytes(content)
                before = self.gh.files()
                with patch.object(sys, "argv", ["update_trending", "--root", str(self.root)]), patch.object(trending, "request") as network:
                    self.assertEqual(trending.main(), 1)
                    network.assert_not_called()
                self.assertEqual(before, self.gh.files())

    def test_fetch_failure_preserves_old_outputs(self):
        before = self.gh.files()
        with patch.object(sys, "argv", ["update_trending", "--root", str(self.root)]), patch.object(trending, "request", side_effect=TaskError("网络失败")):
            self.assertEqual(trending.main(), 1)
        self.assertEqual(before, self.gh.files())

    def test_empty_repos_and_invalid_config(self):
        with self.assertRaises(TaskError):
            trending.build_outputs({"README.md": self.readme}, [], "daily", "", 25, 10, NOW)
        for args in [("yearly", "", 25, 10), ("daily", "../../evil", 25, 10), ("daily", "", 26, 10), ("daily", "", 25, 0)]:
            with self.assertRaises(TaskError):
                trending.validate_config(*args)
        self.assertEqual(trending.source_url("monthly", "c++"), "https://github.com/trending/c%2B%2B?since=monthly")


class CollectionTests(IsolatedTest):
    def fields(self, **kwargs):
        return collect.parse_form(form(**kwargs))

    def test_form_optional_and_multiline(self):
        fields = self.fields()
        self.assertEqual(fields["功能说明"], "")
        self.assertEqual(fields["个人备注"], "")
        fields = self.fields(description="第一行\n第二行 | [x]", notes="")
        self.assertEqual(fields["功能说明"], "第一行\n第二行 | [x]")
        self.assertEqual(fields["个人备注"], "")
        self.assertEqual(collect.parse_form(form().replace("\n", "\r\n"))["分类"], "通用工具")

    def test_invalid_urls_categories_and_fields_write_nothing(self):
        before = self.gh.files()
        for url in ("http://github.com/o/r", "https://evil.com/o/r", "https://github.com/o/r/issues", "https://github.com/o/r?x=1", "https://github.com/o/r#readme", "https://github.com/o/r.git", "https://user@github.com/o/r", "https://github.com:443/o/r", "https://github.com/o/%72", "https://github.com/o/..", "https://github.com/o/r\nanything"):
            with self.subTest(url=url), self.assertRaises(TaskError):
                self.fields(url=url)
        for category in ("未知", "../../evil", "LLM", "合集", "工具", "VPN"):
            with self.assertRaises(TaskError):
                self.fields(category=category)
        with self.assertRaises(TaskError):
            collect.parse_form(form() + "\n### 个人备注\nx")
        self.assertEqual(before, self.gh.files())

    def test_add_preserves_existing_text_and_special_characters(self):
        files = self.gh.files()
        notes = "old | [link] <script> & `code`\\\nnew"
        outputs, location, duplicate = collect.collection_outputs(files, repository(), self.fields(notes=notes), lambda name: repository())
        path = collect.COLLECTION_FILE
        self.assertEqual(location, path + "#通用工具")
        self.assertFalse(duplicate)
        original_text, sections = collect.inspect_sections(files[path])
        section = sections["通用工具"]
        table = section.table
        insertion = section.start + len("".join(table.lines[:table.insert_at]))
        prefix = original_text[:insertion].encode()
        suffix = original_text[insertion:].encode()
        self.assertTrue(outputs[path].startswith(prefix))
        self.assertTrue(outputs[path].endswith(suffix))
        text = outputs[path].decode()
        self.assertIn("old \\| \\[link\\] &lt;script&gt; &amp; \\`code\\`", text)
        self.assertIn("<br>new", text)
        parsed = collection_table(outputs[path])
        self.assertEqual(parsed.entries, [("owner/one", 101)])
        self.assertIn("Original description", text)
        write_local(self.root, outputs)
        old = outputs[path]
        second, _, _ = collect.collection_outputs(self.gh.files(), repository("owner/two", 102), self.fields(), lambda name: repository())
        old_row = next(line for line in old.splitlines() if b"github-repo-id" in line)
        self.assertIn(old_row, second[path])
        self.assertEqual(collection_table(second[path]).entries, [("owner/two", 102), ("owner/one", 101)])
        self.assertLess(second[path].index(b"github-repo-id:102"), second[path].index(b"github-repo-id:101"))

    def test_collection_short_name_full_link_and_default_badge(self):
        repo = repository("saki4510t/UVCCamera", 123456, "library and sample to access to UVC web camera on non-rooted Android device")
        fields = self.fields(url=repo["html_url"], category="其它", notes="keep my notes")
        outputs, location, duplicate = collect.collection_outputs(self.gh.files(), repo, fields, lambda name: self.fail("Empty collection needs no resolver"))
        table = collection_table(outputs[collect.COLLECTION_FILE], "其它")
        row = collect.cells(next(line for line in table.lines if "github-repo-id:" in line))
        self.assertFalse(duplicate)
        self.assertEqual(location, collect.COLLECTION_FILE + "#其它")
        self.assertEqual(row[0], "UVCCamera <!-- github-repo-id:123456 -->")
        self.assertEqual(row[1], "[saki4510t/UVCCamera](https://github.com/saki4510t/UVCCamera)")
        self.assertEqual(row[2], "[![Stars](https://img.shields.io/github/stars/saki4510t/UVCCamera)](https://github.com/saki4510t/UVCCamera/stargazers)")
        self.assertEqual(row[3], repo["description"])
        self.assertEqual(row[4], "keep my notes")

    def test_legacy_open_link_rows_still_deduplicate_and_stay_unchanged(self):
        outputs, _, _ = collect.collection_outputs(self.gh.files(), repository(), self.fields(notes="legacy notes"), lambda name: repository())
        path = collect.COLLECTION_FILE
        legacy = outputs[path].decode().replace("| one <!--", "| owner/one <!--").replace("[owner/one](https://github.com/owner/one)", "[打开](https://github.com/owner/one)")
        files = self.gh.files()
        files[path] = legacy.encode()
        old_row = next(line for line in legacy.splitlines() if "github-repo-id:" in line)
        self.assertIn("[打开]", old_row)
        repeated, _, duplicate = collect.collection_outputs(files, repository(), self.fields(notes="do not overwrite"), lambda name: self.fail("Known ID needs no API request"))
        self.assertTrue(duplicate)
        self.assertEqual(repeated, {})
        additions, _, _ = collect.collection_outputs(files, repository("owner/two", 102), self.fields(), lambda name: self.fail("Known ID needs no API request"))
        self.assertIn(old_row, additions[path].decode().splitlines())

    def test_dedup_across_categories_and_rename(self):
        outputs, path, _ = collect.collection_outputs(self.gh.files(), repository(), self.fields(category="大模型", notes="保留旧备注"), lambda name: repository())
        write_local(self.root, outputs)
        before = self.gh.files()
        renamed = repository("new-owner/new-name", 101)
        outputs, found, duplicate = collect.collection_outputs(before, renamed, self.fields(category="通用工具", notes="不要覆盖"), lambda name: self.fail("ID should avoid API lookup"))
        self.assertEqual(outputs, {})
        self.assertTrue(duplicate)
        self.assertEqual(found, path)
        self.assertEqual(before, self.gh.files())

    def test_manual_legacy_row_resolves_canonical_identity(self):
        path = collect.COLLECTION_FILE
        files = self.gh.files()
        outputs, _, _ = collect.collection_outputs(files, repository(), self.fields(), lambda name: repository())
        files[path] = outputs[path].replace(b" <!-- github-repo-id:101 -->", b"")
        outputs, _, duplicate = collect.collection_outputs(files, repository("renamed/new", 101), self.fields(), lambda name: repository("renamed/new", 101))
        self.assertTrue(duplicate)
        self.assertEqual(outputs, {})

    def test_malformed_table_fails_without_changes(self):
        path = collect.COLLECTION_FILE
        before = self.gh.files()
        for bad in ("# no table", before[path].decode().replace("| Stars |", "| unexpected |"), before[path].decode().replace("| --- |", "| -- |", 1), before[path].decode() + "\n| broken |\n"):
            files = before.copy()
            files[path] = bad.encode()
            with self.assertRaises(TaskError):
                collect.collection_outputs(files, repository(), self.fields(), lambda name: repository())
        self.assertEqual(before, self.gh.files())

    def test_each_category_only_changes_its_section_and_preserves_crlf(self):
        path = collect.COLLECTION_FILE
        files = self.gh.files()
        files[path] = files[path].replace(b"\n", b"\r\n")
        original, sections = collect.inspect_sections(files[path])
        for category in collect.CATEGORIES:
            with self.subTest(category=category):
                outputs, location, _ = collect.collection_outputs(files, repository(), self.fields(category=category), lambda name: repository())
                section = sections[category]
                output = outputs[path]
                self.assertEqual(set(outputs), {path})
                self.assertEqual(location, path + "#" + category.lower())
                self.assertTrue(output.startswith(original[:section.start].encode()))
                self.assertTrue(output.endswith(original[section.end:].encode()))
                self.assertNotIn(b"\n", output.replace(b"\r\n", b""))
                for name, parsed in collect.inspect_sections(output)[1].items():
                    self.assertEqual(parsed.table.entries, [("owner/one", 101)] if name == category else [])

    def test_category_marker_errors_preserve_file(self):
        path = collect.COLLECTION_FILE
        before = self.gh.files()
        text = before[path].decode()
        start = "<!-- COLLECTION:tools:START -->"
        end = "<!-- COLLECTION:tools:END -->"
        cases = [text.replace(start, ""), text.replace(end, ""), text + "\n" + start + "\n", text.replace(start, "__START__").replace(end, start).replace("__START__", end), text.replace(start, "prefix " + start), text.replace(end, "").replace("<!-- COLLECTION:llm:END -->", end + "\n<!-- COLLECTION:llm:END -->"), text + "\n| orphan | row | bad | table | here |\n"]
        for text in cases:
            with self.subTest(text=text):
                files = before.copy()
                files[path] = text.encode()
                with self.assertRaises(TaskError):
                    collect.collection_outputs(files, repository(), self.fields(), lambda name: repository())
                self.assertEqual(before, self.gh.files())

    def test_categories_match_form_sections_and_navigation(self):
        expected = ["大模型", "深度学习", "学习资源", "资源合集", "通用工具", "网络与代理", "股票", "其它"]
        self.assertEqual(list(collect.CATEGORIES), expected)
        template = (ROOT / ".github/ISSUE_TEMPLATE/collect-repo.yml").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"^        - (.+)$", template, re.M), expected)
        collection = (ROOT / collect.COLLECTION_FILE).read_bytes()
        self.assertEqual(list(collect.inspect_sections(collection)[1]), expected)
        homepage = (ROOT / "README.md").read_text(encoding="utf-8")
        for category in expected:
            self.assertEqual(self.fields(category=category)["分类"], category)
            self.assertIn(f"[{category}]({collect.collection_location(category)})", homepage)
            self.assertIn(f"[{category}](#{category.lower()})", collection.decode())

    def test_user_collections_preserved_on_add_and_deduplicated(self):
        path = collect.COLLECTION_FILE
        files = {path: (ROOT / path).read_bytes()}
        expected = {"大模型": [], "深度学习": [], "学习资源": [], "资源合集": [], "通用工具": [("docsifyjs/docsify", 74260508)], "网络与代理": [("clashbk/clash", 1054714122), ("KaringX/clashmi", 966153123)], "股票": [], "其它": [("saki4510t/UVCCamera", 19403028)]}
        sections = collect.inspect_sections(files[path])[1]
        for category, entries in expected.items():
            for entry in entries:
                self.assertIn(entry, sections[category].table.entries)
            for name, repo_id in entries:
                outputs, location, duplicate = collect.collection_outputs(files, repository(name, repo_id), self.fields(category="资源合集", notes="should not replace"), lambda name: self.fail("Verified IDs should avoid legacy API lookups"))
                self.assertEqual(outputs, {})
                self.assertTrue(duplicate)
                self.assertEqual(location, collect.collection_location(category))
        outputs, _, _ = collect.collection_outputs(files, repository(), self.fields(), lambda name: self.fail("No legacy rows expected"))
        for line in files[path].splitlines():
            if b"github-repo-id:" in line:
                self.assertIn(line, outputs[path].splitlines())
        self.assertEqual(collection_table(outputs[path], "网络与代理").text, sections["网络与代理"].table.text)

    def test_untrusted_author_or_editor_cannot_write(self):
        before = self.gh.files()
        for author, actor in (("reader", "editor"), ("writer", "reader")):
            self.gh.issue["user"]["login"] = author
            with self.subTest(author=author, actor=actor), self.assertRaises(TaskError):
                collect.process(self.gh, self.gh.event(actor), "issues")
            self.assertEqual(self.gh.issue["state"], "open")
            self.assertEqual(before, self.gh.files())
        self.assertEqual(self.gh.ref_calls, 0)

    def test_stale_event_rejected_and_non_collection_skipped(self):
        before = self.gh.files()
        event = self.gh.event()
        self.gh.issue["body"] = form(notes="unauthorized newer body")
        with self.assertRaises(TaskError):
            collect.process(self.gh, event, "issues")
        self.gh.issue["title"] = "normal issue"
        collect.process(self.gh, self.gh.event(), "issues")
        self.assertEqual(before, self.gh.files())
        event = self.gh.event(action="edited")
        event["changes"] = {"title": {"from": "old"}}
        collect.process(self.gh, event, "issues")
        with self.assertRaises(TaskError):
            collect.process(self.gh, event, "pull_request")

    def test_failure_open_and_success_close(self):
        before = self.gh.files()
        self.gh.issue["body"] = form(category="unknown")
        with self.assertRaises(TaskError):
            collect.process(self.gh, self.gh.event(), "issues")
        self.assertEqual(before, self.gh.files())
        self.assertEqual(self.gh.issue["state"], "open")
        self.gh.issue["body"] = form()
        collect.process(self.gh, self.gh.event(action="edited"), "issues")
        self.assertEqual(self.gh.issue["state"], "closed")
        self.assertEqual(before["README.md"], (self.root / "README.md").read_bytes())
        self.assertEqual(before["SETUP.md"], (self.root / "SETUP.md").read_bytes())
        self.assertIn("collections/README.md#%E9%80%9A%E7%94%A8%E5%B7%A5%E5%85%B7", self.gh.comments[-1]["body"])

    def test_rerun_after_close_failure_does_not_duplicate(self):
        event = self.gh.event()
        self.gh.close_fail = True
        with self.assertRaises(TaskError):
            collect.process(self.gh, event, "issues")
        first = self.gh.files()
        self.assertEqual(self.gh.issue["state"], "open")
        self.gh.close_fail = False
        collect.process(self.gh, event, "issues")
        self.assertEqual(first, self.gh.files())
        self.assertEqual(self.gh.issue["state"], "closed")
        self.assertEqual(sum("<!-- collection-result:" in c["body"] for c in self.gh.comments), 1)

    def test_api_failure_keeps_files_and_issue_open(self):
        before = self.gh.files()
        self.gh.repos.clear()
        with self.assertRaises(TaskError):
            collect.process(self.gh, self.gh.event(), "issues")
        self.assertEqual(before, self.gh.files())
        self.assertEqual(self.gh.issue["state"], "open")


class CommitTests(IsolatedTest):
    def test_identical_outputs_no_empty_commit(self):
        self.assertFalse(self.gh.publish(lambda files: files, trending.allowed, "test"))
        self.assertEqual(len(self.gh.commits), 0)

    def test_branch_protection_no_partial_outputs(self):
        before = self.gh.files()
        self.gh.reject_ref = True
        with self.assertRaises(TaskError):
            self.gh.publish(self.builder, trending.allowed, "test")
        self.assertEqual(before, self.gh.files())

    @patch("common.time.sleep")
    def test_trending_race_preserves_collection_and_manual_readme(self, _):
        new_readme = self.readme.replace("手动开头".encode(), "新手动开头".encode())
        collection_path = collect.COLLECTION_FILE
        new_collection = (self.root / collection_path).read_bytes() + "\n人工备注\n".encode()
        self.gh.patch_hook = lambda: self.gh.external_update({"README.md": new_readme, collection_path: new_collection})
        self.gh.publish(self.builder, trending.allowed, "trending")
        self.assertTrue((self.root / "README.md").read_bytes().startswith("新手动开头".encode()))
        self.assertEqual((self.root / collection_path).read_bytes(), new_collection)
        self.assertEqual(self.gh.ref_calls, 2)

    @patch("common.time.sleep")
    def test_two_collection_race_retains_both_entries(self, _):
        def competing_issue():
            fields = collect.parse_form(form(notes="other issue notes"))
            outputs, _, _ = collect.collection_outputs(self.gh.files(), repository("owner/two", 102), fields, lambda name: repository())
            self.gh.external_update(outputs)
        self.gh.patch_hook = competing_issue
        collect.process(self.gh, self.gh.event(), "issues")
        table = collection_table((self.root / collect.COLLECTION_FILE).read_bytes())
        self.assertEqual(table.entries, [("owner/one", 101), ("owner/two", 102)])
        self.assertIn("other issue notes", table.text)

    @patch("common.time.sleep")
    def test_different_categories_share_file_without_lost_entries(self, _):
        def competing_issue():
            fields = collect.parse_form(form(category="大模型", notes="keep other category notes"))
            outputs, _, _ = collect.collection_outputs(self.gh.files(), repository("owner/two", 102), fields, lambda name: repository())
            self.gh.external_update(outputs)
        self.gh.patch_hook = competing_issue
        collect.process(self.gh, self.gh.event(), "issues")
        content = (self.root / collect.COLLECTION_FILE).read_bytes()
        self.assertEqual(collection_table(content, "通用工具").entries, [("owner/one", 101)])
        self.assertEqual(collection_table(content, "大模型").entries, [("owner/two", 102)])
        self.assertIn("keep other category notes", collection_table(content, "大模型").text)
        self.assertEqual(collection_table(content, "网络与代理").entries, [])

    @patch("common.time.sleep")
    def test_same_repo_concurrent_issue_deduplicates(self, _):
        def competing_issue():
            outputs, _, _ = collect.collection_outputs(self.gh.files(), repository(), collect.parse_form(form(category="网络与代理", notes="first note")), lambda name: repository())
            self.gh.external_update(outputs)
        self.gh.patch_hook = competing_issue
        collect.process(self.gh, self.gh.event(), "issues")
        content = (self.root / collect.COLLECTION_FILE).read_bytes()
        entries = [entry for section in collect.inspect_sections(content)[1].values() for entry in section.table.entries]
        self.assertEqual(entries, [("owner/one", 101)])
        self.assertIn("first note", collection_table(content, "网络与代理").text)
        self.assertEqual(collection_table(content, "通用工具").entries, [])

    @patch("common.time.sleep")
    def test_collection_race_preserves_trending(self, _):
        outputs = self.builder(self.gh.files())
        self.gh.patch_hook = lambda: self.gh.external_update(outputs)
        collect.process(self.gh, self.gh.event(), "issues")
        for path, content in outputs.items():
            self.assertEqual((self.root / path).read_bytes(), content)

    def test_write_scope_enforced(self):
        before = self.gh.files()
        with self.assertRaises(TaskError):
            self.gh.publish(lambda files: {"SETUP.md": b"bad"}, trending.allowed, "test")
        self.assertEqual(before, self.gh.files())

    def test_issue_changes_during_processing_abort(self):
        before = self.gh.files()
        snapshot = self.gh.snapshot
        def changed(allowed):
            self.gh.issue["body"] = form(notes="newer body")
            return snapshot(allowed)
        self.gh.snapshot = changed
        with self.assertRaises(TaskError):
            collect.process(self.gh, self.gh.event(), "issues")
        self.assertEqual(before, self.gh.files())

    @patch("common.time.sleep")
    def test_conflicts_stop_after_five_attempts(self, _):
        original_api = self.gh.api
        def racing_api(path, method="GET", data=None):
            if method == "PATCH" and "/git/refs/" in path:
                self.gh.external_update({"SETUP.md": (self.gh.head + " manual").encode()})
            return original_api(path, method, data)
        self.gh.api = racing_api
        with self.assertRaises(TaskError):
            self.gh.publish(self.builder, trending.allowed, "test")
        self.assertEqual(self.gh.ref_calls, 5)
        self.assertEqual((self.root / "README.md").read_bytes(), self.readme)

    def test_lost_success_response_does_not_publish_twice(self):
        original_api = self.gh.api
        def lost_response(path, method="GET", data=None):
            result = original_api(path, method, data)
            if method == "PATCH" and "/git/refs/" in path:
                raise TaskError("response lost")
            return result
        self.gh.api = lost_response
        self.assertTrue(self.gh.publish(self.builder, trending.allowed, "test"))
        self.assertEqual(self.gh.ref_calls, 1)


class ReliabilityTests(IsolatedTest):
    @patch("common.time.sleep")
    def test_network_read_retries_but_write_does_not(self, sleep):
        with patch("common.urlopen", side_effect=URLError("timeout")) as network:
            with self.assertRaises(TaskError):
                request("https://github.com/trending")
            self.assertEqual(network.call_count, 3)
            self.assertEqual(network.call_args.kwargs["timeout"], 30)
        with patch("common.urlopen", side_effect=URLError("timeout")) as network:
            with self.assertRaises(TaskError):
                request("https://api.github.com/example", method="POST", data={})
            self.assertEqual(network.call_count, 1)

    def test_rate_limit_message(self):
        error = HTTPError("https://api.github.com/example", 403, "Forbidden", {}, None)
        with patch("common.urlopen", side_effect=error):
            with self.assertRaisesRegex(TaskError, "权限不足或接口限流"):
                request("https://api.github.com/example")

    def test_local_io_failure_rolls_back(self):
        import common
        original = common.os.replace
        calls = 0
        def replace(source, target):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise OSError("disk write failure")
            return original(source, target)
        before = self.gh.files()
        with patch("common.os.replace", side_effect=replace):
            with self.assertRaises(TaskError):
                write_local(self.root, {"README.md": b"new", "trending/data/latest.json": b"new"})
        self.assertEqual(before, self.gh.files())

    def test_unicode_line_breaks_do_not_break_table(self):
        fields = collect.parse_form(form(notes="first\u2028second\x85third"))
        outputs, _, _ = collect.collection_outputs(self.gh.files(), repository(), fields, lambda name: repository())
        table = collection_table(outputs[collect.COLLECTION_FILE])
        self.assertEqual(len(table.entries), 1)
        self.assertIn("first<br>second<br>third", table.text)

    def test_real_snapshot_decodes_only_allowed_paths(self):
        gh = GitHub("me/project", "test-token")
        def api(path, method="GET", data=None):
            if path == gh.base:
                return {"default_branch": "branch/with-slash"}
            if path.endswith("/git/ref/heads/branch%2Fwith-slash"):
                return {"object": {"sha": "head"}}
            if path.endswith("/git/commits/head"):
                return {"tree": {"sha": "tree"}}
            if path.endswith("/git/trees/tree?recursive=1"):
                return {"tree": [{"path": "README.md", "type": "blob", "mode": "100644", "sha": "blob"}, {"path": "SETUP.md", "type": "blob", "mode": "100644", "sha": "other"}], "truncated": False}
            if path.endswith("/git/blobs/blob"):
                return {"content": base64.b64encode(self.readme).decode()}
            self.fail("Unexpected request: " + path)
        gh.api = api
        branch, head, tree, files = gh.snapshot(lambda p: p == "README.md")
        self.assertEqual(branch, "branch/with-slash")
        self.assertEqual(files, {"README.md": self.readme})


if __name__ == "__main__":
    unittest.main()
