"""Fetch the actual GitHub Trending HTML and generate all views before writing."""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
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
    badge_url = "https://img.shields.io/github/stars/" + quote(repo["name"], safe="/")
    return f"[![Stars]({badge_url})]({repo['url']}/stargazers)"


def table(repos, period):
    lines = [f"| 排名 | 仓库 | 简介 | 主要语言 | 累计 Stars（抓取时） | {PERIODS[period][1]}新增 Stars | 动态 Stars |", "| --- | --- | --- | --- | --- | --- | --- |"]
    for repo in repos:
        lines.append(f"| {repo['rank']} | [{markdown(repo['name'])}]({repo['url']}) | {markdown(repo['description'])} | {markdown(repo['language'])} | {markdown(repo['total_stars'])} | {markdown(repo['period_stars'])} | {stars_badge(repo)} |")
    return "\n".join(lines)


def history_path(day):
    return f"trending/history/{day:%Y-%m}.md"


def render_month(day, days):
    dates = sorted(days, reverse=True)
    links = " · ".join(f"[{key[-2:]} 日](#{key})" for key in dates)
    header = (f"# {day:%Y-%m} · GitHub Trending 历史\n\n"
              "[返回首页](../../README.md) · [完整榜单](../README.md) · [全部月份](./)\n\n"
              f"## 日期导航\n\n{links}\n\n")
    return (header + "".join(f"## {key}\n\n{days[key].rstrip()}\n\n[返回日期导航](#日期导航)\n\n"
                             for key in dates).rstrip() + "\n").encode()


def read_month(files, day):
    content = files.get(history_path(day))
    if content is None:
        return {}
    text = content.decode("utf-8").replace("\r\n", "\n")
    days = {}
    for key, body in re.findall(r"^## (\d{4}-\d\d-\d\d)\n\n(.*?)\n\n\[返回日期导航\]\(#日期导航\)$", text, re.M | re.S):
        if key in days or not key.startswith(day.strftime("%Y-%m-")):
            raise TaskError("月度历史日期重复或月份不符。")
        stamp = datetime.strptime(key, "%Y-%m-%d")
        previous_names(body.encode(), stamp, None)
        days[key] = body
    if not days or render_month(day, days) != text.encode():
        raise TaskError("无法识别月度历史结构，已保留原文件。")
    return days


def previous_names(content, day, source):
    if content is None:
        return None
    text = content.decode("utf-8")
    origin = re.search(r"\[官方来源\]\(([^)]+)\)", text)
    count = re.search(r"实际 (\d+) 个仓库", text)
    if not origin or not count or f"更新时间：{day:%Y-%m-%d} " not in text:
        raise TaskError("无法识别昨日快照，请检查日期、来源和仓库数量。")
    if source and origin[1] != source:
        return None
    # Read the repository column only, including rows inside collapsed sections.
    rows = re.findall(r"^\| (\d+) \| \[[^\n]*?\]\(https://github\.com/([\w.-]+/[\w.-]+)\) \|", text, re.M)
    names = {name.casefold() for _, name in rows}
    if not names or len(names) != int(count[1]) or len(rows) != len(names):
        raise TaskError("昨日快照的仓库行与总数不符，停止更新。")
    for extra in re.findall(r"^<!-- HOME-EXTRA: ([^ ]+/[^ ]+) -->$", text, re.M):
        names.add(extra.casefold())
    return names


def build_outputs(files, repos, period, language, limit, home_limit, now, load_extra=None):
    readme = validate_readme(files.get("README.md"))
    if not repos:
        raise TaskError("拒绝写入空榜单。")
    date, timestamp = now.strftime("%Y-%m-%d"), now.strftime("%Y-%m-%d %H:%M:%S UTC")
    title = "GitHub Trending " + PERIODS[period][0]
    scope = language or "全部编程语言"
    notice = "新增 Stars 来自 Trending 页面展示，并非本脚本计算的精确 24 小时增量；累计及新增数值按页面原样展示。"
    display_notice = "累计 Stars 和本期新增 Stars 是上方抓取时间的快照。动态 Stars 是独立的 shields.io 徽章，会随服务缓存更新，可能受 GitHub 图片代理及浏览器缓存延迟影响，不保证实时；徽章加载慢或不可用时仍可查看抓取值。"
    update = f"更新时间：{timestamp} · 语言：{scope} · 实际 {len(repos)} 个仓库"
    yesterday = now - timedelta(days=1)
    source = source_url(period, language)
    days = read_month(files, now)
    baseline = days if now.month == yesterday.month else read_month(files, yesterday)
    prior = baseline.get(yesterday.date().isoformat())
    previous = previous_names(prior.encode() if prior else None, yesterday, source)
    fresh, returning = [], []
    for repo in repos:
        target = returning if previous and repo["name"].casefold() in previous else fresh
        target.append(repo)
    if previous is None:
        summary = "昨日没有同周期、同语言的快照，展示本次榜单。"
    else:
        summary = f"与 {yesterday:%Y-%m-%d} 相比，新上榜 {len(fresh)} 个，连续上榜 {len(returning)} 个。排名沿用官方榜单。"
    logging.info(summary)
    overview = f"{update}\n\n{summary}"
    empty = "今天没有新上榜的项目。"
    selected = fresh[:home_limit]
    groups = [(period, selected, "新上榜" if previous else "热门项目")]
    seen = {r["name"].casefold() for r in repos} | (previous or set())
    extras = []
    remaining = home_limit - len(selected)
    for candidate in PERIODS:
        if not remaining or not load_extra or candidate == period:
            continue
        picks = []
        for item in load_extra(candidate):
            key = item["name"].casefold()
            if key in seen:
                continue
            seen.add(key)
            picks.append(item)
            extras.append(dict(item, period=candidate))
            remaining -= 1
            if not remaining:
                break
        if picks:
            groups.append((candidate, picks, "补充推荐"))
    if remaining and returning:
        groups.append((period, returning[:remaining], "连续上榜"))
    preview = "\n\n".join(
        f"#### [{PERIODS[k][0]}]({source_url(k, language)}) · {label}（{len(rows)}）\n\n{table(rows, k)}"
        for k, rows, label in groups if rows)
    heading = f"热门项目 · 首页推荐 {sum(len(rows) for _, rows, _ in groups)} 个"
    archive_extra = "".join(f"<!-- HOME-EXTRA: {item['name']} -->\n" for item in extras)

    listing = table(fresh, period) if fresh else empty
    if returning:
        listing += (f"\n\n<details>\n<summary>查看连续上榜的 {len(returning)} 个项目</summary>"
                    f"\n\n{table(returning, period)}\n\n</details>")
    footer = f"{notice}\n\n{display_notice}"
    home_overview = overview.replace("实际 ", PERIODS[period][0] + "共 ")
    home = f"\n\n### {heading}\n\n{home_overview}\n\n{preview}\n\n[浏览本月历史]({history_path(now)})\n\n{footer}\n\n"
    start, end = readme.index(START) + len(START), readme.index(END)
    full = f"# {title}\n\n{overview}\n\n[返回首页](../README.md) · [本月历史](history/{now:%Y-%m}.md) · [历史记录](history/) · [结构化数据](data/latest.json) · [官方来源]({source})\n\n{listing}\n\n{footer}\n"
    history = f"### {title}\n\n{overview}\n\n[官方来源]({source})\n\n{listing}\n\n{footer}\n"
    days[date] = history + archive_extra
    data = {"homepage_supplements": extras, "schema_version": 2, "updated_at": now.isoformat().replace("+00:00", "Z"), "date": date,
            "timezone": "UTC", "period": period, "language": language or None, "limit": limit,
            "home_limit": home_limit, "source": source, "stars_note": notice,
            "compared_with": yesterday.date().isoformat() if previous is not None else None,
            "repositories": fresh, "returning_repositories": returning}
    return {"README.md": (readme[:start] + home + readme[end:]).encode(), "trending/README.md": full.encode(), history_path(now): render_month(now, days), "trending/data/latest.json": (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode()}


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
        cache = {}

        def load_extra(period):
            if period not in cache:
                extra_url = source_url(period, args.language)
                logging.info("补充首页推荐 %s", extra_url)
                cache[period] = parse_trending(request(extra_url), period, 25)
            return cache[period]

        def builder(files):
            return build_outputs(files, repos, args.period, args.language, args.limit, args.home_limit, now, load_extra)
        baseline = history_path(now - timedelta(days=1))
        if args.publish:
            paths = {baseline, "README.md", "trending/README.md", "trending/data/latest.json", history_path(now)}
            GitHub(os.getenv("GITHUB_REPOSITORY"), os.getenv("GITHUB_TOKEN")).publish(builder, lambda path: path in paths, "chore: update GitHub Trending")
        else:
            files = {"README.md": readme.read_bytes()}
            for path in {baseline, history_path(now)}:
                if (args.root / path).exists():
                    files[path] = (args.root / path).read_bytes()
            write_local(args.root, builder(files))
        logging.info("完成：%d 个仓库，%s。", len(repos), PERIODS[args.period][0])
        return 0
    except (TaskError, OSError, ValueError) as exc:
        logging.error("更新失败：%s", exc)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
