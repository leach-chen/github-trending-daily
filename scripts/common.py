"""Shared HTTP, Markdown and atomic GitHub commit support (Python 3.10+)."""
from __future__ import annotations

import base64
import html
import json
import logging
import os
from pathlib import Path
import random
import re
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

LOG = logging.getLogger(__name__)


class TaskError(RuntimeError):
    pass


class APIError(TaskError):
    def __init__(self, status, message):
        self.status = status
        super().__init__(message)


def markdown(value):
    if value is None or not str(value).strip():
        return "—"
    value = html.escape(str(value), quote=False)
    value = re.sub(r"([\\`*_[\]{}|~])", r"\\\1", value)
    return re.sub(r"\r\n|[\n\r\v\f\x1c-\x1e\x85\u2028\u2029]", "<br>", value.strip())


def request(url, *, token=None, method="GET", data=None, attempts=3):
    headers = {"User-Agent": "github-trending-daily/1.0", "Accept": "application/vnd.github+json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
        headers["X-GitHub-Api-Version"] = "2022-11-28"
    body = None if data is None else json.dumps(data).encode()
    if body is not None:
        headers["Content-Type"] = "application/json"
    for attempt in range(attempts):
        try:
            with urlopen(Request(url, headers=headers, data=body, method=method), timeout=30) as response:
                content = response.read(10 * 1024 * 1024 + 1)
                if len(content) > 10 * 1024 * 1024:
                    raise TaskError("响应过大，已停止处理。")
                return content
        except HTTPError as exc:
            retryable = exc.code in (429, 500, 502, 503, 504)
            if method == "GET" and retryable and attempt + 1 < attempts:
                time.sleep(min(8, 2 ** attempt))
                continue
            hint = {403: "权限不足或接口限流，请检查 Actions 权限及 API 配额。", 429: "接口限流，请稍后重试。", 404: "资源不存在、不是公开仓库，或 Token 无权访问。"}.get(exc.code, "服务请求失败。")
            raise APIError(exc.code, f"HTTP {exc.code}：{hint}") from exc
        except (URLError, TimeoutError, OSError) as exc:
            if method == "GET" and attempt + 1 < attempts:
                time.sleep(min(8, 2 ** attempt))
                continue
            raise TaskError("网络请求失败或超时，请稍后重试。") from exc
    raise TaskError("网络请求失败。")


class GitHub:
    def __init__(self, repository, token):
        if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository or "") or not token:
            raise TaskError("缺少合法的 GITHUB_REPOSITORY 或 GITHUB_TOKEN。")
        self.repository, self.token = repository, token

    def api(self, path, method="GET", data=None):
        content = request("https://api.github.com" + path, token=self.token, method=method, data=data)
        try:
            return json.loads(content) if content else None
        except ValueError as exc:
            raise TaskError("GitHub API 返回了无法识别的数据。") from exc

    @property
    def base(self):
        return f"/repos/{self.repository}"

    def snapshot(self, allowed):
        metadata = self.api(self.base)
        branch = metadata["default_branch"]
        head = self.api(f"{self.base}/git/ref/heads/{quote(branch, safe='')}")["object"]["sha"]
        tree_sha = self.api(f"{self.base}/git/commits/{head}")["tree"]["sha"]
        tree = self.api(f"{self.base}/git/trees/{tree_sha}?recursive=1")
        if tree.get("truncated"):
            raise TaskError("仓库文件树过大，无法安全读取完整文件列表。")
        files = {}
        for entry in tree["tree"]:
            if allowed(entry["path"]):
                if entry["type"] != "blob" or entry.get("mode") != "100644":
                    raise TaskError(f"不支持的文件类型：{entry['path']}")
                blob = self.api(f"{self.base}/git/blobs/{entry['sha']}")
                files[entry["path"]] = base64.b64decode(blob["content"])
        return branch, head, tree_sha, files

    def publish(self, builder, allowed, message, before_write=None, retries=5):
        """Compare-and-rebuild on races; a non-forced ref update atomically publishes all files."""
        for attempt in range(retries):
            branch, head, tree_sha, files = self.snapshot(allowed)
            outputs = builder(files)
            if any(not allowed(path) for path in outputs):
                raise TaskError("输出超出了允许写入的范围。")
            changes = {p: b for p, b in outputs.items() if files.get(p) != b}
            if before_write:
                before_write()
            if not changes:
                LOG.info("没有文件差异，不创建提交。")
                return False
            entries = []
            for path, content in changes.items():
                blob = self.api(self.base + "/git/blobs", "POST", {"encoding": "base64", "content": base64.b64encode(content).decode()})
                entries.append({"path": path, "mode": "100644", "type": "blob", "sha": blob["sha"]})
            tree = self.api(self.base + "/git/trees", "POST", {"base_tree": tree_sha, "tree": entries})
            commit = self.api(self.base + "/git/commits", "POST", {"message": message, "tree": tree["sha"], "parents": [head]})
            if before_write:
                before_write()
            try:
                self.api(f"{self.base}/git/refs/heads/{quote(branch, safe='')}", "PATCH", {"sha": commit["sha"], "force": False})
                LOG.info("已提交 %d 个文件：%s", len(changes), commit["sha"])
                return True
            except TaskError as exc:
                current = self.api(f"{self.base}/git/ref/heads/{quote(branch, safe='')}")["object"]["sha"]
                if current == commit["sha"]:
                    return True  # Request succeeded but its response was lost.
                if current == head:
                    raise TaskError("提交未写入：请检查默认分支保护规则和 Actions 写权限。") from exc
                LOG.warning("默认分支已被其他任务更新，重新读取并生成（%d/%d）。", attempt + 1, retries)
                time.sleep(random.uniform(0.3, 1.2))
        raise TaskError("并发更新重试次数已用尽；未覆盖其他提交，请重新运行任务。")


def write_local(root: Path, outputs):
    """Prepare everything before replacement; roll back ordinary I/O failures."""
    originals, prepared = {}, {}
    try:
        for name, content in outputs.items():
            target = root / name
            originals[name] = target.read_bytes() if target.exists() else None
            target.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as handle:
                prepared[name] = Path(handle.name)
                handle.write(content)
        for name, temp in prepared.items():
            os.replace(temp, root / name)
    except OSError as exc:
        for name, content in originals.items():
            target = root / name
            if content is None:
                target.unlink(missing_ok=True)
            else:
                target.write_bytes(content)
        raise TaskError("写入文件失败，已尝试恢复原文件。") from exc
    finally:
        for temp in prepared.values():
            temp.unlink(missing_ok=True)
