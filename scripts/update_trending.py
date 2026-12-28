"""Fetch the actual GitHub Trending HTML and generate all views before writing."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
import re
from urllib.parse import quote

from bs4 import BeautifulSoup

from common import GitHub, TaskError, markdown, request, write_local

START = "<!-- TRENDING:START -->"
END = "<!-- TRENDING:END -->"
PERIODS = {"daily": ("日榜", "今日", "today"), "weekly": ("周榜", "本周", "this week"), "monthly": ("月榜", "本月", "this month")}


def validate_config(period, language, limit, home_limit):
    if period not in PERIODS or not 1 <= limit <= 25 or not 1 <= home_limit <= 25:
        raise TaskError("周期必须为 daily/weekly/monthly，榜单数量和首页数量须在 1–25 之间。")
    if language and not re.fullmatch(r"[a-z0-9][a-z0-9+#.\-]*", language):
        raise TaskError("语言必须为 GitHub Trending 的语言标识，例如 python、typescript 或 c++。")


def source_url(period, language):
    return "https://github.com/trending" + ("/" + quote(language, safe="") if language else "") + "?since=" + period


def validate_readme(content):
    if content is None:
        raise TaskError("根目录 README.md 不存在。")
    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise TaskError("README.md 必须使用 UTF-8 编码。") from exc
    if text.count(START) != 1 or text.count(END) != 1 or text.index(START) >= text.index(END):
        raise TaskError("README 自动区域标记缺失、重复或顺序错误，未更新任何榜单。")
    return text


def count_text(value):
    value = value.strip()
    if not re.fullmatch(r"\d[\d,]*(?:\.\d+)?[kKmM]?", value):
        raise TaskError("Trending Stars 字段格式异常，可能是页面结构变化。")
    return value


def parse_trending(content, period="daily", limit=25):
    soup = BeautifulSoup(content, "html.parser")
    rows = soup.select("article.Box-row")
    if not rows:
        raise TaskError("Trending 页面没有可识别的榜单，保留旧数据。")
    repos, seen = [], set()
    for article in rows:
        anchor = article.select_one("h2 a")
        href = anchor.get("href", "") if anchor else ""
        if not re.fullmatch(r"/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+/?", href):
            raise TaskError("Trending 仓库名称或链接异常，停止更新。")
        name = href.strip("/")
        heading = re.sub(r"\s+", "", anchor.get_text())
        if heading.casefold() != name.casefold():
            raise TaskError("Trending 仓库名称与链接不一致。")
        stars = article.select_one(f'a[href="/{name}/stargazers"]')
        language = article.select_one('[itemprop="programmingLanguage"]')
        description = article.select_one("p")
        growth = None
        for span in article.select("span"):
            text = " ".join(span.stripped_strings)
            match = re.fullmatch(r"([\d,.]+[kKmM]?)\s+stars?\s+(today|this week|this month)", text)
            if match:
                if match[2] != PERIODS[period][2]:
                    raise TaskError("Trending 页面周期与请求配置不一致。")
                growth = count_text(match[1])
            elif re.search(r"\bstars?\s+(today|this week|this month)\b", text):
                raise TaskError("Trending 本期新增 Stars 字段异常。")
        if name.casefold() in seen:
            continue
        seen.add(name.casefold())
        repos.append({"rank": len(repos) + 1, "name": name, "url": "https://github.com/" + name,
                      "description": " ".join(description.stripped_strings) if description else None,
                      "language": language.get_text(strip=True) if language else None,
                      "total_stars": count_text(stars.get_text(strip=True)) if stars else None,
                      "period_stars": growth})
    if not repos:
        raise TaskError("Trending 解析结果为空。")
    return repos[:limit]


def stars_badge(repo):
    badge_url = "https://img.shields.io/github/stars/" + quote(repo["name"], safe="/") + "?style=flat"
    return f"[![Stars]({badge_url})]({repo['url']}/stargazers)"


def table(repos, period):
    lines = [f"| 排名 | 仓库 | 简介 | 主要语言 | 累计 Stars（抓取时） | {PERIODS[period][1]}新增 Stars | 动态 Stars |", "| --- | --- | --- | --- | --- | --- | --- |"]
    for repo in repos:
        lines.append(f"| {repo['rank']} | [{markdown(repo['name'])}]({repo['url']}) | {markdown(repo['description'])} | {markdown(repo['language'])} | {markdown(repo['total_stars'])} | {markdown(repo['period_stars'])} | {stars_badge(repo)} |")
    return "\n".join(lines)


def build_outputs(files, repos, period, language, limit, home_limit, now):
    readme = validate_readme(files.get("README.md"))
    if not repos:
        raise TaskError("拒绝写入空榜单。")
    date, timestamp = now.strftime("%Y-%m-%d"), now.strftime("%Y-%m-%d %H:%M:%S UTC")
    title = "GitHub Trending " + PERIODS[period][0]
    scope = language or "全部编程语言"
    notice = "新增 Stars 来自 Trending 页面展示，并非本脚本计算的精确 24 小时增量；累计及新增数值按页面原样展示。"
    display_notice = "累计 Stars 和本期新增 Stars 是上方抓取时间的快照。动态 Stars 是独立的 shields.io 徽章，会随服务缓存更新，可能受 GitHub 图片代理及浏览器缓存延迟影响，不保证实时；徽章加载慢或不可用时仍可查看抓取值。"
    update = f"更新时间：{timestamp} · 语言：{scope} · 实际 {len(repos)} 个仓库"
    home = f"\n\n### 最新热门 · {PERIODS[period][0]}\n\n{update}\n\n{table(repos[:home_limit], period)}\n\n{notice}\n\n{display_notice}\n\n"
    start, end = readme.index(START) + len(START), readme.index(END)
    full = f"# {title}\n\n{update}\n\n[返回首页](../README.md) · [历史记录](history/) · [结构化数据](data/latest.json) · [官方来源]({source_url(period, language)})\n\n{table(repos, period)}\n\n{notice}\n\n{display_notice}\n"
    history = f"# {date} · {title}\n\n{update}\n\n[返回首页](../../README.md) · [完整榜单](../README.md) · [全部历史](./) · [官方来源]({source_url(period, language)})\n\n{table(repos, period)}\n\n{notice}\n\n{display_notice}\n"
    data = {"schema_version": 1, "updated_at": now.isoformat().replace("+00:00", "Z"), "date": date, "timezone": "UTC", "period": period, "language": language or None, "limit": limit, "home_limit": home_limit, "source": source_url(period, language), "stars_note": notice, "repositories": repos}
    return {"README.md": (readme[:start] + home + readme[end:]).encode(), "trending/README.md": full.encode(), f"trending/history/{date}.md": history.encode(), "trending/data/latest.json": (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode()}


def allowed(path):
    return path == "README.md" or path.startswith("trending/")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--period", default="daily")
    parser.add_argument("--language", default="")
    parser.add_argument("--limit", type=int, default=25)
    parser.add_argument("--home-limit", type=int, default=10)
    parser.add_argument("--publish", action="store_true", help="通过 GITHUB_TOKEN 原子提交到默认分支")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    try:
        validate_config(args.period, args.language, args.limit, args.home_limit)
        # Validate local checkout before spending a network request; publish validates latest again.
        readme = args.root / "README.md"
        validate_readme(readme.read_bytes() if readme.exists() else None)
        url = source_url(args.period, args.language)
        logging.info("抓取官方 Trending：%s", url)
        repos = parse_trending(request(url), args.period, args.limit)
        now = datetime.now(timezone.utc)
        builder = lambda files: build_outputs(files, repos, args.period, args.language, args.limit, args.home_limit, now)
        if args.publish:
            paths = {"README.md", "trending/README.md", "trending/data/latest.json", f"trending/history/{now:%Y-%m-%d}.md"}
            GitHub(os.getenv("GITHUB_REPOSITORY"), os.getenv("GITHUB_TOKEN")).publish(builder, lambda path: path in paths, "chore: update GitHub Trending")
        else:
            write_local(args.root, builder({"README.md": readme.read_bytes()}))
        logging.info("完成：%d 个仓库，%s。", len(repos), PERIODS[args.period][0])
        return 0
    except (TaskError, OSError, ValueError) as exc:
        logging.error("更新失败：%s", exc)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
