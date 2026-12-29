"""Handle trusted issue events; no issue text is ever executed as a command."""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
import logging
import os
from pathlib import Path
import re
from urllib.parse import quote, urlsplit

from common import GitHub, TaskError, markdown

COLLECTION_FILE = "collections/README.md"
CATEGORIES = {
    "大模型": "llm",
    "深度学习": "deep-learning",
    "学习资源": "learning",
    "资源合集": "bundles",
    "通用工具": "tools",
    "网络与代理": "network",
    "股票": "stocks",
    "其它": "other",
}
FIELDS = ("仓库链接", "分类", "功能说明", "个人备注")
HEADER = ["名称", "链接", "Stars", "功能说明", "个人备注"]
EMPTY = {"", "_No response_", "No response"}
LOG = logging.getLogger(__name__)


def parse_form(body):
    sections = re.split(r"(?m)^### ([^\r\n]+)\r?\n", body or "")
    if sections[0].strip() or len(sections) != 1 + 2 * len(FIELDS):
        raise TaskError("无法识别收藏表单，请保留四个原始字段标题，并在对应标题下填写内容。")
    values = {}
    for i in range(1, len(sections), 2):
        key, value = sections[i].strip(), sections[i + 1].strip()
        if key not in FIELDS or key in values:
            raise TaskError("表单字段缺失、重复或包含未知字段。")
        values[key] = "" if value in EMPTY else value
    if not values["仓库链接"]:
        raise TaskError("请填写公开 GitHub 仓库的首页链接。")
    if values["分类"] not in CATEGORIES:
        raise TaskError(f"未知分类，请从{'、'.join(CATEGORIES)}中选择。")
    parse_repo_url(values["仓库链接"])
    return values


def parse_repo_url(url):
    try:
        if not isinstance(url, str) or re.search(r"[\s\x00-\x1f\x7f]", url):
            raise ValueError()
        parts = urlsplit(url)
        if parts.scheme != "https" or parts.netloc.lower() != "github.com" or parts.query or parts.fragment:
            raise ValueError()
        match = re.fullmatch(r"/([A-Za-z0-9](?:[A-Za-z0-9-]{0,38}))/([A-Za-z0-9_.-]+)/?", parts.path)
        if not match or match[2] in (".", "..") or match[2].lower().endswith(".git"):
            raise ValueError()
        return match[1] + "/" + match[2]
    except (ValueError, TypeError) as exc:
        raise TaskError("链接必须是 https://github.com/所有者/仓库 的公开仓库首页，不能含子页面、查询参数或片段。") from exc


def fetch_repo(gh, name):
    repo = gh.api("/repos/" + name)
    canonical = repo.get("full_name")
    url = repo.get("html_url", "")
    if not canonical or parse_repo_url(url).casefold() != canonical.casefold() or repo.get("private") is not False or not isinstance(repo.get("id"), int) or repo["id"] <= 0:
        raise TaskError("API 未返回有效的公开仓库信息，未添加收藏。")
    return repo


def cells(line):
    line = line.strip()
    if not line.startswith("|") or not line.endswith("|"):
        raise TaskError("精选表格必须使用以 | 开始和结束的五列表格。")
    result, current, escapes = [], [], 0
    for char in line[1:-1]:
        if char == "|" and escapes % 2 == 0:
            result.append("".join(current).strip())
            current, escapes = [], 0
        else:
            current.append(char)
            escapes = escapes + 1 if char == "\\" else 0
    result.append("".join(current).strip())
    if len(result) != 5:
        raise TaskError("精选表格不是五列，或包含未转义的 |；请修正后重试。")
    return result


@dataclass
class CollectionTable:
    text: str
    lines: list
    insert_at: int
    newline: str
    entries: list


def inspect_table(content):
    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise TaskError("精选文件必须为 UTF-8 编码。") from exc
    lines = text.splitlines(keepends=True)
    headers = [i for i, line in enumerate(lines) if line.strip().startswith("|") and cells(line) == HEADER]
    if len(headers) != 1:
        raise TaskError("精选文件需要且只能包含一个“名称、链接、Stars、功能说明、个人备注”表格。")
    start = headers[0]
    if start + 1 >= len(lines) or not all(re.fullmatch(r":?-{3,}:?", c) for c in cells(lines[start + 1])):
        raise TaskError("精选表格分隔行格式不正确。")
    index, entries = start + 2, []
    while index < len(lines) and lines[index].lstrip().startswith("|"):
        row = cells(lines[index])
        link = re.fullmatch(r"\[[^\]\r\n]*\]\((https://github\.com/[^\s)]+)\)", row[1])
        if not link:
            raise TaskError("已有精选条目的链接列无法识别；请使用 [所有者/仓库](https://github.com/所有者/仓库)。")
        name = parse_repo_url(link[1])
        markers = re.findall(r"<!-- github-repo-id:(\d+) -->", lines[index])
        if len(markers) > 1:
            raise TaskError("已有条目的仓库 ID 标记重复。")
        entries.append((name, int(markers[0]) if markers else None))
        index += 1
    # A second table or dangling table row is ambiguous: never guess or overwrite it.
    if any(line.lstrip().startswith("|") for line in lines[index:]):
        raise TaskError("精选文件存在额外表格或被空行拆开的条目，无法安全追加。")
    # New collections belong immediately below the header and separator.
    return CollectionTable(text, lines, start + 2, "\r\n" if "\r\n" in text else "\n", entries)


@dataclass
class CollectionSection:
    start: int
    end: int
    table: CollectionTable


def inspect_sections(content):
    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise TaskError("精选文件必须为 UTF-8 编码。") from exc
    sections, ranges = {}, []
    for category, section_id in CATEGORIES.items():
        start_marker = f"<!-- COLLECTION:{section_id}:START -->"
        end_marker = f"<!-- COLLECTION:{section_id}:END -->"
        if text.count(start_marker) != 1 or text.count(end_marker) != 1:
            raise TaskError(f"“{category}”分类标记缺失或重复，请恢复唯一一组标记。")
        if not all(re.search(r"(?m)^" + re.escape(marker) + r"\r?$", text) for marker in (start_marker, end_marker)):
            raise TaskError(f"“{category}”分类标记必须独占一行。")
        begin, end = text.index(start_marker), text.index(end_marker)
        if begin >= end:
            raise TaskError(f"“{category}”分类标记顺序错误。")
        start = begin + len(start_marker)
        sections[category] = CollectionSection(start, end, inspect_table(text[start:end].encode()))
        ranges.append((begin, end + len(end_marker)))
    ranges.sort()
    if any(left[1] > right[0] for left, right in zip(ranges, ranges[1:])):
        raise TaskError("分类标记不能嵌套或重叠。")
    outside, previous = [], 0
    for begin, end in ranges:
        outside.append(text[previous:begin])
        previous = end
    outside.append(text[previous:])
    if any(line.lstrip().startswith("|") for line in "\n".join(outside).splitlines()):
        raise TaskError("发现分类标记之外的表格，请将收藏条目放在对应分类标记内。")
    return text, sections


def collection_location(category):
    return COLLECTION_FILE + "#" + category.lower()


def collection_outputs(files, repo, fields, resolver):
    if COLLECTION_FILE not in files:
        raise TaskError(f"缺少收藏文件 {COLLECTION_FILE}，请先创建模板。")
    text, sections = inspect_sections(files[COLLECTION_FILE])
    existing = [(category, name, repo_id) for category, section in sections.items() for name, repo_id in section.table.entries]
    for category, name, repo_id in existing:
        if name.casefold() == repo["full_name"].casefold() or repo_id == repo["id"]:
            return {}, collection_location(category), True
    # Stable IDs survive renames. Resolve manually added rows lacking an ID via the API.
    for category, name, repo_id in existing:
        if repo_id is None and resolver(name)["id"] == repo["id"]:
            return {}, collection_location(category), True
    category = fields["分类"]
    section = sections[category]
    table = section.table
    name, url = repo["full_name"], repo["html_url"]
    display_name = name.rsplit("/", 1)[-1]
    description = fields["功能说明"] or repo.get("description")
    badge = f"https://img.shields.io/github/stars/{quote(name, safe='/')}"
    row = f"| {markdown(display_name)} <!-- github-repo-id:{repo['id']} --> | [{markdown(name)}]({url}) | [![Stars]({badge})]({url}/stargazers) | {markdown(description)} | {markdown(fields['个人备注'])} |{table.newline}"
    prefix = "".join(table.lines[:table.insert_at])
    if prefix and not prefix.endswith(("\n", "\r")):
        prefix += table.newline
    updated_section = prefix + row + "".join(table.lines[table.insert_at:])
    output = (text[:section.start] + updated_section + text[section.end:]).encode()
    return {COLLECTION_FILE: output}, collection_location(category), False


def authorized(gh, user):
    login = user.get("login", "")
    if user.get("type") != "User" or not re.fullmatch(r"[A-Za-z0-9-]+", login):
        raise TaskError("只有拥有本仓库写权限的用户可以自动录入收藏。")
    permission = gh.api(f"{gh.base}/collaborators/{quote(login, safe='')}/permission")
    if permission.get("permission") not in ("write", "maintain", "admin") and permission.get("user", {}).get("permissions", {}).get("push") is not True:
        raise TaskError("Issue 作者和本次编辑者都必须拥有本仓库写权限；本次请求未写入文件。")


def issue_signature(issue):
    return (issue.get("body"), issue.get("title"), issue.get("state"), issue.get("user", {}).get("id"))


def issue_url(gh, number):
    return f"{gh.base}/issues/{number}"


def comment_once(gh, number, body, marker):
    # Read every page: a rerun after a failed close must not repeat its success comment.
    bot = "github-actions[bot]"  # GITHUB_TOKEN is an installation token; /user is unavailable.
    page = 1
    while True:
        comments = gh.api(f"{issue_url(gh, number)}/comments?per_page=100&page={page}")
        if any(c.get("user", {}).get("login") == bot and marker in c.get("body", "") for c in comments):
            return
        if len(comments) < 100:
            break
        page += 1
    gh.api(issue_url(gh, number) + "/comments", "POST", {"body": body + "\n\n" + marker})


def process(gh, event, event_name):
    if event_name != "issues" or event.get("action") not in ("opened", "edited"):
        raise TaskError("仅接受 Issue 新建或正文编辑事件。")
    if event.get("repository", {}).get("full_name", "").casefold() != gh.repository.casefold():
        raise TaskError("触发事件的仓库与执行仓库不一致。")
    event_issue = event.get("issue", {})
    number = event_issue.get("number")
    if not isinstance(number, int) or isinstance(number, bool) or number <= 0:
        raise TaskError("Issue 编号无效。")
    if event.get("action") == "edited" and "body" not in event.get("changes", {}):
        return  # Title-only edits do not request collection writes.
    latest = gh.api(issue_url(gh, number))
    if "pull_request" in latest or not latest.get("title", "").startswith("[收藏]") or latest.get("state") != "open":
        LOG.info("非待处理收藏 Issue，跳过。")
        return
    try:
        authorized(gh, latest.get("user", {}))
        authorized(gh, event.get("sender", {}))
        # An obsolete event must not legitimize a later unauthorized edit.
        if issue_signature(latest) != issue_signature(event_issue):
            raise TaskError("此事件已过期，Issue 已有更新；请等待最新事件，或重新编辑正文后重试。")
        fields = parse_form(latest.get("body"))
        repo = fetch_repo(gh, parse_repo_url(fields["仓库链接"]))
        result = {}

        def guard():
            current = gh.api(issue_url(gh, number))
            if issue_signature(current) != issue_signature(latest):
                raise TaskError("处理期间 Issue 已被修改，已停止写入，请等待新的编辑事件。")
            authorized(gh, current.get("user", {}))
            authorized(gh, event.get("sender", {}))

        def builder(files):
            outputs, location, duplicate = collection_outputs(files, repo, fields, lambda name: fetch_repo(gh, name))
            result.update(location=location, duplicate=duplicate)
            return outputs

        gh.publish(builder, lambda path: path == COLLECTION_FILE, f"chore: collect {repo['full_name']} (#{number})", before_write=guard)
        guard()
        location = result["location"]
        path, anchor = location.split("#", 1)
        branch = gh.api(gh.base)["default_branch"]
        link = f"https://github.com/{gh.repository}/blob/{quote(branch, safe='')}/{quote(path, safe='/')}#{quote(anchor, safe='')}"
        message = "已经收藏，保留原分类和备注。" if result["duplicate"] else "收藏成功。"
        marker = f"<!-- collection-result:{repo['id']}:{location} -->"
        comment_once(gh, number, f"{message}\n\n仓库：{repo['html_url']}\n\n收藏位置：[{location}]({link})", marker)
        guard()
        gh.api(issue_url(gh, number), "PATCH", {"state": "closed", "state_reason": "completed"})
    except TaskError as exc:
        # Never close on failure, even if the commit succeeded but a later API failed.
        LOG.error("收藏处理失败：%s", exc)
        try:
            gh.api(issue_url(gh, number) + "/comments", "POST", {"body": f"收藏未完成：{exc}\n\n请修正后编辑 Issue 正文以重新触发，或在 Actions 页面重新运行失败任务。Issue 保持打开；已写入的项目在重跑时会去重。"})
        except TaskError:
            LOG.error("无法回复 Issue，请查看本次 Actions 日志。")
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--event-path", type=Path, default=os.getenv("GITHUB_EVENT_PATH"))
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    try:
        if not args.event_path:
            raise TaskError("缺少 GitHub 事件文件。")
        with args.event_path.open(encoding="utf-8") as handle:
            event = json.load(handle)
        gh = GitHub(os.getenv("GITHUB_REPOSITORY"), os.getenv("GITHUB_TOKEN"))
        process(gh, event, os.getenv("GITHUB_EVENT_NAME"))
        return 0
    except (TaskError, OSError, ValueError) as exc:
        LOG.error("任务失败：%s", exc)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
