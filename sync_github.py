#!/usr/bin/env python3
"""Discover public GitHub projects and rebuild the portfolio. Python 3 stdlib only."""
import argparse
import copy
import datetime as dt
import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import unquote, urlencode, urlparse
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent
SNAPSHOT = Path("data/github-projects.json")
CONFIG = Path("data/github-sync.json")
PUBLISH_FILES = {str(SNAPSHOT), "index.html", "en/index.html", "lab/index.html", "en/lab/index.html"}


class SyncError(Exception):
    pass


class APIError(SyncError):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


class GitHub:
    def __init__(self):
        self.gh = shutil.which("gh")

    def get(self, endpoint):
        # The user repository endpoint returns public repositories even when gh is logged in.
        if self.gh:
            p = subprocess.run([self.gh, "api", "--hostname", "github.com", "--method", "GET", endpoint],
                               capture_output=True, text=True, timeout=60)
            if not p.returncode:
                return json.loads(p.stdout)
            status = re.search(r"HTTP (\d{3})", p.stderr)
            # An installed but signed-out gh must not prevent anonymous public discovery.
            if not (status and status[1] == "401") and "gh auth login" not in p.stderr:
                raise APIError(int(status[1]) if status else 0, p.stderr.strip())
        request = Request("https://api.github.com/" + endpoint, headers={
            "Accept": "application/vnd.github+json", "User-Agent": "LINTHESIS-public-project-sync",
            "X-GitHub-Api-Version": "2026-03-10"})
        try:
            with urlopen(request, timeout=30) as response:
                return json.load(response)
        except HTTPError as exc:
            raise APIError(exc.code, f"GitHub HTTP {exc.code}: {endpoint}. 可安装并登录 gh 以提高 API 配额。") from exc

    def repositories(self, owner, since):
        repos, page = [], 1
        while True:
            query = urlencode({"type": "owner", "sort": "created", "direction": "desc", "per_page": 100, "page": page})
            batch = self.get(f"users/{owner}/repos?{query}")
            if not isinstance(batch, list):
                raise SyncError("GitHub 未返回仓库列表，本次不更新本地数据。")
            repos.extend(batch)
            if len(batch) < 100 or any(r.get("created_at", "")[:10] < since for r in batch):
                return repos
            page += 1

    def has_content(self, repo):
        if repo.get("size", 0) > 0:
            return True
        try:
            return bool(self.get(f"repos/{repo['full_name']}/commits?per_page=1"))
        except APIError as exc:
            if exc.status == 409:  # Empty repository; retry on the next run.
                return False
            raise


def repository_key(url, owner):
    """Recognize source URLs and Pages links, including their case and trailing slash variants."""
    if not isinstance(url, str):
        return None
    parsed = urlparse(url)
    parts = [unquote(p) for p in parsed.path.split("/") if p]
    if parsed.hostname == "github.com" and len(parts) >= 2 and parts[0].casefold() == owner.casefold():
        return parts[1].removesuffix(".git").casefold()
    if parsed.hostname == f"{owner.casefold()}.github.io" and parts:
        return parts[0].casefold()
    return None


def represented_repositories(content, owner):
    found = set()

    def visit(value):
        if isinstance(value, str):
            key = repository_key(value, owner)
            if key:
                found.add(key)
        elif isinstance(value, list):
            for item in value:
                visit(item)
        elif isinstance(value, dict):
            for item in value.values():
                visit(item)

    visit(content)
    return found


def eligible(repo, config):
    name = repo.get("name", "")
    return (repo.get("private") is False and repo.get("visibility", "public") == "public"
            and repo.get("owner", {}).get("login", "").casefold() == config["owner"].casefold()
            and not any(repo.get(k) for k in ("fork", "archived", "disabled"))
            and bool(re.fullmatch(r"[A-Za-z0-9_.-]+", name))
            and repo.get("created_at", "")[:10] >= config["since"]
            and name.casefold() not in {n.casefold() for n in config.get("exclude", [])})


def make_snapshot(repos, contents, config, has_content):
    owner = config["owner"]
    known = set().union(*(represented_repositories(c, owner) for c in contents))
    projects, seen, empty = [], set(), []
    for repo in sorted(repos, key=lambda r: (r.get("created_at", ""), r.get("name", "")), reverse=True):
        if not eligible(repo, config):
            continue
        key = repo["name"].casefold()
        if key in known or key in seen:
            continue
        seen.add(key)
        if not has_content(repo):
            empty.append(repo["name"])
            continue
        override = config.get("overrides", {}).get(key, {})
        description = (repo.get("description") or "").strip()
        projects.append({
            "repository": f"{owner}/{repo['name']}", "name": override.get("name", repo["name"]),
            "url": f"https://github.com/{owner}/{repo['name']}", "created_at": repo["created_at"],
            "description": {
                "zh": override.get("zh") or description or "查看项目说明、源码与使用方式。",
                "en": override.get("en") or description or "Explore the project documentation, source code and usage on GitHub."
            }
        })
    return {"schema": 1, "owner": owner, "projects": projects}, empty


def merged_lab(content, snapshot, lang):
    # Filtering again at build time lets a manually curated project supersede an old snapshot immediately.
    known = represented_repositories(content, snapshot["owner"])
    extra, seen = [], set()
    for item in snapshot["projects"]:
        key = repository_key(item["url"], snapshot["owner"])
        if key and key not in known and key not in seen:
            extra.append([item["name"], item["url"], item["description"][lang]])
            seen.add(key)
    return extra + copy.deepcopy(content["lab"])


def run(root, *args, capture=False):
    p = subprocess.run(args, cwd=root, text=True, capture_output=capture, timeout=120)
    if p.returncode:
        raise SyncError(f"命令失败：{' '.join(args)}" + (f"\n{p.stderr.strip()}" if capture else ""))
    return p.stdout.strip() if capture else None


def preflight_publish(root, repository):
    if run(root, "git", "status", "--porcelain", capture=True):
        raise SyncError("工作区有未提交修改。请先提交当前修改，或先运行不带 --publish 的同步预览；不会自动混入其他文件。")
    if run(root, "git", "branch", "--show-current", capture=True) != "main":
        raise SyncError("自动发布只在 main 分支运行。")
    remote = run(root, "git", "remote", "get-url", "origin", capture=True)
    accepted = {f"git@github.com:{repository}.git", f"https://github.com/{repository}.git",
                f"https://github.com/{repository}", f"ssh://git@github.com/{repository}.git"}
    if remote not in accepted:
        raise SyncError("origin 与配置的个人主页仓库不一致，停止自动发布。")
    run(root, "git", "fetch", "origin", "main")
    ahead = run(root, "git", "rev-list", "--count", "origin/main..HEAD", capture=True)
    if ahead != "0":
        raise SyncError("本地有尚未推送的提交，请先处理，避免自动发布混入其他提交。")
    run(root, "git", "merge", "--ff-only", "origin/main")


def write_and_build(root, snapshot):
    path = root / SNAPSHOT
    previous = path.read_bytes() if path.exists() else None
    payload = (json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n").encode()
    path.write_bytes(payload)
    try:
        run(root, sys.executable, "build.py")
        run(root, sys.executable, "check.py")
    except (SyncError, subprocess.TimeoutExpired):
        if previous is None:
            path.unlink(missing_ok=True)
        else:
            path.write_bytes(previous)
        # Restore generated pages from the original snapshot; never reset user-authored files.
        run(root, sys.executable, "build.py")
        raise


def publish(root):
    changed = set(run(root, "git", "diff", "--name-only", capture=True).splitlines())
    changed.update(run(root, "git", "ls-files", "--others", "--exclude-standard", capture=True).splitlines())
    if changed - PUBLISH_FILES:
        raise SyncError("检测到同步范围以外的修改，未发布：" + ", ".join(sorted(changed - PUBLISH_FILES)))
    if not changed:
        print("内容没有变化，无需新增提交。")
        return None
    run(root, "git", "diff", "--check")
    run(root, "git", "add", "--", *sorted(changed))
    run(root, "git", "commit", "-m", "Sync public GitHub projects")
    run(root, "git", "push", "origin", "main")
    return run(root, "git", "rev-parse", "HEAD", capture=True)


def wait_for_pages(api, repository, sha, timeout=600):
    deadline, last = time.monotonic() + timeout, None
    while time.monotonic() < deadline:
        data = api.get(f"repos/{repository}/actions/runs?head_sha={sha}&per_page=20")
        runs = [r for r in data.get("workflow_runs", []) if r.get("path") == ".github/workflows/pages.yml"]
        if runs:
            latest = max(runs, key=lambda r: r["id"])
            state = latest["status"]
            if state != last:
                print(f"Pages: {state} · {latest['html_url']}", flush=True)
                last = state
            if state == "completed":
                if latest.get("conclusion") != "success":
                    raise SyncError(f"代码已推送，但 Pages 发布未成功：{latest.get('conclusion')} · {latest['html_url']}")
                print("已上线：https://liamamilin.github.io/LINTHESIS/")
                return
        time.sleep(5)
    raise SyncError("代码已推送，等待 Pages 超时。请在 GitHub Actions 查看部署结果。")


def main(argv=None):
    parser = argparse.ArgumentParser(description="同步公开 GitHub 新项目到个人主页，无第三方 Python 依赖。")
    parser.add_argument("--dry-run", action="store_true", help="只列出同步结果，不写文件、不构建、不发布")
    parser.add_argument("--publish", action="store_true", help="检查后自动提交并推送 main（要求工作区干净）")
    parser.add_argument("--wait", action="store_true", help="与 --publish 一起使用，等待 Pages 生效")
    args = parser.parse_args(argv)
    if args.dry_run and (args.publish or args.wait) or args.wait and not args.publish:
        parser.error("--dry-run 不与发布选项混用；--wait 需要 --publish")
    config = json.loads((ROOT / CONFIG).read_text(encoding="utf-8"))
    if args.publish:
        preflight_publish(ROOT, config["publish_repository"])
        config = json.loads((ROOT / CONFIG).read_text(encoding="utf-8"))
    if not re.fullmatch(r"[A-Za-z0-9-]+", config["owner"]):
        raise SyncError("无效的 GitHub owner")
    dt.date.fromisoformat(config["since"])
    contents = [json.loads((ROOT / "data" / name).read_text(encoding="utf-8"))
                for name in ("content.json", "content.en.json")]
    api = GitHub()
    print("正在读取公开仓库…", flush=True)
    snapshot, empty = make_snapshot(api.repositories(config["owner"], config["since"]), contents, config, api.has_content)
    for item in snapshot["projects"]:
        print(f"  同步：{item['repository']} → 首页实验室 / Lab")
    if empty:
        print("  空仓库本次跳过，下次继续检查：" + ", ".join(empty))
    if not snapshot["projects"]:
        print("没有尚未收录的公开项目；现有精选和中英文介绍保持原样。")
    if args.dry_run:
        print("预览结束，没有修改文件。")
        return 0
    write_and_build(ROOT, snapshot)
    print("本地同步与构建检查完成。", flush=True)
    if args.publish:
        sha = publish(ROOT)
        if args.wait:
            wait_for_pages(api, config["publish_repository"], sha or run(ROOT, "git", "rev-parse", "HEAD", capture=True))
    else:
        print("发布可运行：python3 sync_github.py --publish --wait（先提交当前本地修改）")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (SyncError, OSError, ValueError, subprocess.TimeoutExpired) as exc:
        print(f"同步未完成：{exc}", file=sys.stderr)
        sys.exit(1)
