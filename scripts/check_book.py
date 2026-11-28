#!/usr/bin/env python3
"""验收自查：章节/SUMMARY/图片/索引/链接/脚注/渲染结果。构建后运行。

用法：python3 scripts/check_book.py
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from html import unescape as unescape_html
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote

sys.path.insert(0, str(Path(__file__).resolve().parent))

from book_data import (  # noqa: E402
    CODE_IN_LIST_PREFIXES,
    CODE_IN_LIST_WHITELIST,
    HLJS_PROBE,
    LONG_PRE_LIMIT,
    LONG_PRE_WHITELIST,
)
from split_mdbook import find_thin_split_listings  # noqa: E402

PROJECT = Path(__file__).resolve().parents[1]
SRC = PROJECT / "src"
BOOK = PROJECT / "book"
EXPECTED = ["cover.md", "foreword.md"] + [f"ch{i:02d}.md" for i in range(1, 14)] + ["index.md"]

fails: list[str] = []


def check(ok: bool, label: str, detail: str = "") -> None:
    print(("PASS  " if ok else "FAIL  ") + label + (f"  [{detail}]" if detail else ""))
    if not ok:
        fails.append(label)


def read_md(name: str) -> str:
    return (SRC / name).read_text(encoding="utf-8")


def read_html(name: str) -> str:
    return (BOOK / name).read_text(encoding="utf-8", errors="ignore")


class Refs(HTMLParser):
    """收集 href/src。"""

    def __init__(self) -> None:
        super().__init__()
        self.refs: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        for name, value in attrs:
            if name in {"href", "src"} and value:
                self.refs.append(value)


class Visible(HTMLParser):
    """只要读者看得见的文本：跳过链接、代码、脚本、样式。"""

    SKIP = {"a", "code", "pre", "script", "style"}

    def __init__(self) -> None:
        super().__init__()
        self.depth = dict.fromkeys(self.SKIP, 0)
        self.text: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self.SKIP:
            self.depth[tag] += 1

    def handle_endtag(self, tag: str) -> None:
        if tag in self.SKIP and self.depth[tag]:
            self.depth[tag] -= 1

    def handle_data(self, data: str) -> None:
        if not any(self.depth.values()):
            self.text.append(data)


def visible_text(h: str) -> str:
    picker = Visible()
    picker.feed(h)
    return "".join(picker.text)


def check_structure() -> None:
    missing = [f for f in EXPECTED if not (SRC / f).is_file()]
    check(not missing, f"章节文件 {len(EXPECTED)} 个", ", ".join(missing))
    extra = sorted(p.name for p in SRC.glob("*.md") if p.name not in EXPECTED + ["SUMMARY.md"])
    check(not extra, "没有多余章节文件", ", ".join(extra))

    summary = read_md("SUMMARY.md")
    links = re.findall(r"\]\(([^)]+)\)", summary)
    check(sorted(links) == sorted(EXPECTED), "SUMMARY 条目与章节文件一致", f"{len(links)} 条")
    numbered = re.findall(r"^- \[第\d+章", summary, re.M)
    check(len(numbered) == 13, "SUMMARY 里 13 章都是编号条目", str(len(numbered)))


def check_images() -> None:
    src_imgs = {p.relative_to(SRC).as_posix() for p in (SRC / "images").rglob("*") if p.is_file()}
    book_imgs = {p.relative_to(BOOK).as_posix() for p in (BOOK / "images").rglob("*") if p.is_file()}
    # 126 张 pymupdf4llm 导出图 + 1 张手工补的 ch13 矢量图（assets/images）
    check(len(src_imgs) == 127, "src/images 图片数", str(len(src_imgs)))
    check(src_imgs == book_imgs, "book/images 与 src/images 一致", f"{len(book_imgs)} 张")


def check_index() -> None:
    index = read_md("index.md")
    stragglers = [
        f"{i}: {ln}"
        for i, ln in enumerate(index.splitlines(), 1)
        if re.search(r"[，,、]\s*\d", ln) or re.fullmatch(r"\s*\d+([–-]\d+)?\s*", ln)
    ]
    check(not stragglers, "索引无残留页码", "; ".join(stragglers[:3]))
    check(
        not any(ln.rstrip().endswith(("，", ",")) for ln in index.splitlines()),
        "索引没有以逗号结尾的行",
    )
    check(index.count("\n## ") >= 15, "索引分组保留", str(index.count("\n## ")))


def check_links() -> None:
    if not BOOK.is_dir():
        check(False, "book/ 存在")
        return
    check((BOOK / "index.html").is_file(), "book/index.html 存在")
    check(not list(BOOK.glob("searchindex*.js")), "搜索已关闭（无 searchindex）")

    broken: list[str] = []
    for page in BOOK.glob("*.html"):
        parser = Refs()
        parser.feed(read_html(page.name))
        for ref in parser.refs:
            if ref.startswith(("http://", "https://", "#", "mailto:", "javascript:")):
                continue
            target = (page.parent / unquote(ref.split("#")[0].split("?")[0])).resolve()
            if ref.split("#")[0] and not target.exists():
                broken.append(f"{page.name} -> {ref}")
    check(not broken, "所有相对链接/图片可解析", "; ".join(sorted(broken)[:5]))

    leaks = [p.name for p in BOOK.glob("*.html") if re.search(r"\\&lt;|\\&gt;", read_html(p.name))]
    check(not leaks, "转义没有留下反斜杠", ", ".join(leaks))
    # 伪泛型 <int> 被当标签吞掉时，渲染结果里连字面量都不剩
    check("Option&lt;int&gt;" in read_html("ch08.html"), "ch08 的 Option<int> 未被当标签吞掉")


def check_markdown() -> None:
    page_left = [
        f"{f}:{i}"
        for f in EXPECTED
        for i, ln in enumerate(read_md(f).splitlines(), 1)
        if re.search(r"第\s*\d+\s*页(?!面)", ln)
    ]
    check(not page_left, "正文没有残留页码", ", ".join(page_left[:5]))

    marks = [
        f"{f}:{i}"
        for f in EXPECTED
        for i, ln in enumerate(read_md(f).splitlines(), 1)
        if re.search(r"注\s*\d+\s*[：:]|（注\s*\d+）|<sup>", ln)
    ]
    check(not marks, "没有残留的注释标记/裸 sup", ", ".join(marks[:5]))

    bad: list[str] = []
    n_defs = n_refs = 0
    for f in EXPECTED:
        txt = read_md(f)
        defs = sorted(int(x) for x in re.findall(r"^\[\^(\d+)\]:", txt, re.M))
        refs = [int(x) for x in re.findall(r"\[\^(\d+)\](?!:)", txt)]
        n_defs += len(defs)
        n_refs += len(refs)
        if defs != list(range(1, len(defs) + 1)):
            bad.append(f"{f} 定义编号不连续 {defs}")
        if sorted(set(refs)) != defs:
            bad.append(f"{f} refs={sorted(set(refs))} defs={defs}")
    check(not bad, f"每章脚注引用==定义（{n_defs} 定义 / {n_refs} 引用）", "; ".join(bad[:4]))


def check_render() -> None:
    bare: list[str] = []
    for page in BOOK.glob("*.html"):
        for m in re.finditer(r"https?://\S+", visible_text(read_html(page.name))):
            bare.append(f"{page.name}: {m.group(0)[:40]}")
    check(not bare, "渲染文本里没有裸 URL", "; ".join(bare[:4]))

    # GFM 删除线：PDF 插图里的横线曾被误判成 Strikethrough，任何残留都算回归
    strike: list[str] = []
    for page in BOOK.glob("*.html"):
        h = read_html(page.name)
        for tag in ("del", "s"):
            n = len(re.findall(rf"<{tag}[\s>]", h))
            if n:
                strike.append(f"{page.name}: <{tag}>x{n}")
    check(not strike, "渲染结果里没有删除线 del/s", "; ".join(strike[:6]))

    check_hljs()


def check_hljs() -> None:
    """mdBook 是客户端高亮（book.js 调 hljs.highlightBlock），静态 HTML 里没有
    hljs span，所以直接执行随书的 highlight.js + 补的 fsharp 语法，断言真能着色。
    """
    label = "hljs 能高亮 fsharp（含 sql 回归）"
    ch13 = read_html("ch13.html")
    hljs_assets = sorted(BOOK.glob("highlight-*.js"))
    fs_assets = sorted(BOOK.glob("theme/js/highlight-fsharp-*.js"))
    fs_src = PROJECT / "theme/js/highlight-fsharp.js"
    wired = (
        bool(hljs_assets)
        and bool(fs_assets)
        and fs_assets[0].name in ch13
        and "language-fsharp" in ch13
        and fs_src.is_file()
        and 'registerLanguage("fsharp"' in fs_src.read_text(encoding="utf-8")
    )
    node = shutil.which("node")
    if not wired:
        check(False, label, "语法补丁没接上或 ch13 没有 fsharp 代码块")
        return
    if node is None:
        check(False, label, "缺少 node，无法执行随书 highlight.js")
        return
    probe = subprocess.run(
        [node, "-e", HLJS_PROBE, str(hljs_assets[0]), str(fs_assets[0])],
        capture_output=True, text=True, timeout=120,
    )
    if probe.returncode == 0:
        detail = probe.stdout.strip()
    else:
        err = [ln for ln in probe.stderr.strip().splitlines() if ln.strip()]
        detail = next((ln for ln in err if "Error" in ln), err[0] if err else "node 执行失败")
    check(probe.returncode == 0, label, detail[:140])


def check_code_layout() -> None:
    thin: list[str] = []
    for md in sorted(SRC.glob("*.md")):
        lines = md.read_text(encoding="utf-8").splitlines()
        for hit in find_thin_split_listings(lines):
            thin.append(f"{md.name}:{hit['a_close'] + 1} 夹层={hit['gap']}")
    check(not thin, "没有被切断的代码清单（薄夹层断块 0 处）", "; ".join(thin[:4]))

    # 渲染结果里不许"代码被排成列表项"：<li> 内 >=3 个 <code> 且纯文本以代码符号开头。
    code_in_list: list[str] = []
    for page in sorted(BOOK.glob("*.html")):
        if page.name == "print.html":
            continue
        for li in re.findall(r"<li>(.*?)</li>", read_html(page.name), re.S):
            if li.count("<code") < 3:
                continue
            text = unescape_html(re.sub(r"<[^>]+>", "", li)).strip()
            if not text.startswith(CODE_IN_LIST_PREFIXES):
                continue
            if any(page.name == f and text.startswith(p) for f, p in CODE_IN_LIST_WHITELIST):
                continue
            code_in_list.append(f"{page.name}: {text[:48]}")
    check(not code_in_list, "渲染结果里没有把代码排成列表项的地方（<li> 内 ≥3 段代码 0 处）",
          "; ".join(code_in_list[:3]))

    # 被 PDF 分页拍平的清单会留下一条几百字符的单行。
    long_pre: list[str] = []
    for page in sorted(BOOK.glob("*.html")):
        if page.name == "print.html":
            continue
        for pre in re.findall(r"<pre><code[^>]*>(.*?)</code></pre>", read_html(page.name), re.S):
            text = unescape_html(re.sub(r"<[^>]+>", "", pre))
            for line in text.split("\n"):
                if len(line) <= LONG_PRE_LIMIT:
                    continue
                if any(page.name == f and line.startswith(p) for f, p in LONG_PRE_WHITELIST):
                    continue
                long_pre.append(f"{page.name}: len={len(line)} {line[:40]}")
    check(not long_pre, "代码块里没有超长行（<pre> 内单行 >110 字符 0 处）",
          "; ".join(long_pre[:3]))


def main() -> int:
    check_structure()
    check_images()
    check_index()
    check_links()
    check_markdown()
    check_render()
    check_code_layout()

    print()
    if fails:
        print(f"{len(fails)} 项未通过")
        return 1
    print("全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
