import copy
import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import sync_github as sync


def repo(name, **values):
    return {"name": name, "full_name": f"liamamilin/{name}", "owner": {"login": "liamamilin"},
            "created_at": "2026-12-01T08:00:00Z", "private": False, "visibility": "public",
            "fork": False, "archived": False, "size": 10, "description": "A useful project", **values}


class SyncTests(unittest.TestCase):
    def setUp(self):
        self.config = {"owner": "liamamilin", "since": "2026-11-22", "exclude": ["LINTHESIS"]}
        self.content = {"home": {"lead": "glint"}, "projects": [{"slug": "glint", "links": [
            {"url": "https://github.com/liamamilin/Glint"}]}],
            "series": [{"items": [["Course", "https://liamamilin.github.io/Living-English-A-B2/"]]}],
            "lab": [["Hand edited", "https://github.com/liamamilin/hand-edited", "My wording"]]}

    def test_public_only_and_empty_retried(self):
        candidates = [repo("new"), repo("secret", private=True), repo("hidden", visibility="private"),
                      repo("fork", fork=True), repo("archive", archived=True), repo("LINTHESIS"),
                      repo("empty", size=0), repo("old", created_at="2020-01-01T00:00:00Z"),
                      repo("other-owner", owner={"login": "someone-else"})]
        snapshot, empty = sync.make_snapshot(candidates, [self.content], self.config, lambda r: r["size"] > 0)
        self.assertEqual([p["name"] for p in snapshot["projects"]], ["new"])
        self.assertEqual(empty, ["empty"])
        candidates[6]["size"] = 5
        next_snapshot, _ = sync.make_snapshot(candidates, [self.content], self.config, lambda r: r["size"] > 0)
        self.assertEqual({p["name"] for p in next_snapshot["projects"]}, {"new", "empty"})

    def test_curated_source_and_pages_links_are_not_duplicated(self):
        snapshot, _ = sync.make_snapshot([repo("glint"), repo("Living-English-A-B2"), repo("HAND-EDITED")],
                                        [self.content], self.config, lambda r: self.fail("Already represented"))
        self.assertEqual(snapshot["projects"], [])
        self.assertEqual(sync.repository_key("https://github.com/liamamilin/Glint.git/", "liamamilin"), "glint")

    def test_repeat_run_is_deterministic_and_preserves_editorial_content(self):
        original = copy.deepcopy(self.content)
        candidates = [repo("B"), repo("A"), repo("A")]
        first, _ = sync.make_snapshot(candidates, [self.content], self.config, lambda r: True)
        second, _ = sync.make_snapshot(list(reversed(candidates)), [self.content], self.config, lambda r: True)
        self.assertEqual(first, second)
        rows = sync.merged_lab(self.content, first, "en")
        self.assertEqual(rows[-1], original["lab"][0])
        self.assertEqual(self.content, original)

    def test_manual_promotion_supersedes_old_generated_snapshot(self):
        snapshot, _ = sync.make_snapshot([repo("new")], [self.content], self.config, lambda r: True)
        self.content["projects"].append({"links": [{"url": "https://github.com/liamamilin/new"}]})
        self.assertEqual(sync.merged_lab(self.content, snapshot, "zh"), self.content["lab"])

    def test_bilingual_override_and_missing_description(self):
        self.config["overrides"] = {"new": {"name": "New Project", "zh": "中文介绍", "en": "English intro"}}
        snapshot, _ = sync.make_snapshot([repo("new", description=None), repo("unnamed", description=None)],
                                        [self.content], self.config, lambda r: True)
        by_name = {p["repository"].split("/")[1]: p for p in snapshot["projects"]}
        self.assertEqual(by_name["new"]["description"], {"zh": "中文介绍", "en": "English intro"})
        self.assertEqual(by_name["unnamed"]["description"]["zh"], "查看项目说明、源码与使用方式。")

    def test_build_failure_restores_original_snapshot_and_never_publishes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "data").mkdir()
            original = b'{"schema": 1, "owner": "liamamilin", "projects": []}\n'
            (root / sync.SNAPSHOT).write_bytes(original)
            with patch.object(sync, "run", side_effect=[None, sync.SyncError("broken link"), None]) as run:
                with self.assertRaises(sync.SyncError):
                    sync.write_and_build(root, {"schema": 1, "owner": "liamamilin", "projects": ["new"]})
            self.assertEqual((root / sync.SNAPSHOT).read_bytes(), original)
            self.assertFalse(any("git" in call.args for call in run.call_args_list))

    def test_publication_refuses_unrelated_work_and_wrong_remote(self):
        with patch.object(sync, "run", return_value=" M draft.txt") as run:
            with self.assertRaises(sync.SyncError):
                sync.preflight_publish(Path("."), "liamamilin/LINTHESIS")
            self.assertEqual(run.call_count, 1)
        with patch.object(sync, "run", side_effect=["", "main", "git@github.com:other/repo.git"]) as run:
            with self.assertRaises(sync.SyncError):
                sync.preflight_publish(Path("."), "liamamilin/LINTHESIS")
            self.assertEqual(run.call_count, 3)

    def test_publication_does_not_stage_unexpected_files(self):
        with patch.object(sync, "run", side_effect=["index.html\ndraft.txt", ""]) as run:
            with self.assertRaises(sync.SyncError):
                sync.publish(Path("."))
            self.assertFalse(any("add" in call.args for call in run.call_args_list))

    def test_repository_listing_fetches_more_than_one_page(self):
        api = sync.GitHub()
        first_page = [repo(f"recent-{i}") for i in range(100)]
        with patch.object(api, "get", side_effect=[first_page, [repo("older", created_at="2026-01-01T00:00:00Z")]]) as get:
            items = api.repositories("liamamilin", "2026-11-22")
        self.assertEqual(len(items), 101)
        self.assertIn("page=2", get.call_args.args[0])

    def test_api_failure_leaves_snapshot_untouched(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "data").mkdir()
            (root / sync.CONFIG).write_text(json.dumps(self.config))
            for name in ("content.json", "content.en.json"):
                (root / "data" / name).write_text(json.dumps(self.content))
            original = b'{"schema":1,"owner":"liamamilin","projects":[]}\n'
            (root / sync.SNAPSHOT).write_bytes(original)
            with patch.object(sync, "ROOT", root), patch.object(sync, "GitHub") as api:
                api.return_value.repositories.side_effect = sync.APIError(503, "temporarily unavailable")
                with self.assertRaises(sync.APIError):
                    sync.main([])
            self.assertEqual((root / sync.SNAPSHOT).read_bytes(), original)

    def test_failed_pages_run_is_reported_as_failure(self):
        with patch.object(sync, "GitHub") as api:
            api.get.return_value = {"workflow_runs": [{"id": 1, "path": ".github/workflows/pages.yml",
                "status": "completed", "conclusion": "failure", "html_url": "https://github.com/run/1"}]}
            with self.assertRaisesRegex(sync.SyncError, "Pages 发布未成功"):
                sync.wait_for_pages(api, "liamamilin/LINTHESIS", "exact-commit")
            self.assertIn("head_sha=exact-commit", api.get.call_args.args[0])

    def test_signed_out_gh_falls_back_to_public_rest(self):
        api = sync.GitHub()
        api.gh = "/mock/gh"
        with patch.object(sync.subprocess, "run", return_value=SimpleNamespace(returncode=1,
                stderr="To get started with GitHub CLI, please run: gh auth login", stdout="")), \
                patch.object(sync, "urlopen", return_value=io.BytesIO(b'[]')) as request:
            self.assertEqual(api.get("users/liamamilin/repos"), [])
            self.assertEqual(request.call_args.args[0].full_url, "https://api.github.com/users/liamamilin/repos")


if __name__ == "__main__":
    unittest.main()
