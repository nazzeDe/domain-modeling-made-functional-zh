#!/usr/bin/env python3
"""验收自查：章节/SUMMARY/图片/索引/链接。构建后运行。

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

PROJECT = Path(__file__).resolve().parents[1]
SRC = PROJECT / "src"
BOOK = PROJECT / "book"
EXPECTED = ["cover.md", "foreword.md"] + [f"ch{i:02d}.md" for i in range(1, 14)] + ["index.md"]

fails: list[str] = []


def check(ok: bool, label: str, detail: str = "") -> None:
    print(("PASS  " if ok else "FAIL  ") + label + (f"  [{detail}]" if detail else ""))
    if not ok:
        fails.append(label)


class Refs(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.refs: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        for name, value in attrs:
            if name in {"href", "src"} and value:
                self.refs.append(value)


# mdBook 的高亮是客户端做的（book.js 调 hljs.highlightBlock），静态 HTML 里本来
# 就没有 hljs span，所以这里直接执行随书的 highlight.js + theme/js 里补的 fsharp
# 语法，断言真的能产出 hljs-keyword。hljs 换了版本、语法文件没被复制、注入断了，
# 都会在这里失败，而不是静默回到纯文本。
HLJS_PROBE = r"""
const fs = require("fs");
global.window = global;
global.document = { addEventListener: function () {}, querySelectorAll: function () { return []; } };
eval(fs.readFileSync(process.argv[1], "utf8"));
eval(fs.readFileSync(process.argv[2], "utf8"));
function run(code, lang) {
  const v = String(hljs.versionString || "");
  if (v.startsWith("11") || v.startsWith("12")) {
    return hljs.highlight(code, { language: lang }).value;
  }
  return hljs.highlight(lang, code).value;
}
const fsOut = run('let f x = if x > 0 then "pos" else 1', "fsharp");
if (fsOut.indexOf("hljs-keyword") < 0) {
  console.error("fsharp output has no hljs-keyword: " + fsOut);
  process.exit(1);
}
const sqlOut = run("select id from orders where id = 1", "sql");
if (sqlOut.indexOf("hljs-keyword") < 0) {
  console.error("sql output has no hljs-keyword: " + sqlOut);
  process.exit(1);
}
// mdBook 的 highlight.js 构建只导出 highlightBlock（没有 highlightAll），
// 我们的注入脚本必须走 highlightBlock；这里用桩 DOM 跑一遍注入脚本本身，
// 确认它真的会去重高亮 fsharp 代码块（写错 API 名会在这里暴露）。
if (typeof hljs.highlightBlock !== "function") {
  console.error("bundle has no hljs.highlightBlock");
  process.exit(1);
}
let handler = null;
let calls = 0;
const fakeEl = { className: "language-fsharp" };
global.document = {
  addEventListener: function (name, fn) { if (name === "DOMContentLoaded") handler = fn; },
  querySelectorAll: function () { return [fakeEl]; },
  createElement: function () { return {}; },
};
hljs.highlightBlock = function (el) { if (el === fakeEl) calls += 1; };
eval(fs.readFileSync(process.argv[2], "utf8"));
if (!handler) { console.error("injected script registers no DOMContentLoaded handler"); process.exit(1); }
handler();
if (calls !== 1) { console.error("injected script did not re-highlight the fsharp block"); process.exit(1); }
console.log("hljs " + hljs.versionString + ": fsharp-keyword=ok sql-keyword=ok rehighlight=ok");
"""

def main() -> int:
    # 1) 章节文件
    missing = [f for f in EXPECTED if not (SRC / f).is_file()]
    check(not missing, f"章节文件 {len(EXPECTED)} 个", ", ".join(missing))
    extra = sorted(p.name for p in SRC.glob("*.md") if p.name not in EXPECTED + ["SUMMARY.md"])
    check(not extra, "没有多余章节文件", ", ".join(extra))

    # 2) SUMMARY 条目
    summary = (SRC / "SUMMARY.md").read_text(encoding="utf-8")
    links = re.findall(r"\]\(([^)]+)\)", summary)
    check(
        sorted(links) == sorted(EXPECTED),
        "SUMMARY 条目与章节文件一致",
        f"{len(links)} 条",
    )
    numbered = re.findall(r"^- \[第\d+章", summary, re.M)
    check(len(numbered) == 13, "SUMMARY 里 13 章都是编号条目", str(len(numbered)))

    # 3) 图片
    src_imgs = {p.relative_to(SRC).as_posix() for p in (SRC / "images").rglob("*") if p.is_file()}
    book_imgs = {p.relative_to(BOOK).as_posix() for p in (BOOK / "images").rglob("*") if p.is_file()}
    # 126 张 pymupdf4llm 导出图 + 1 张手工补的 ch13 矢量图（assets/images）
    check(len(src_imgs) == 127, "src/images 图片数", str(len(src_imgs)))
    check(src_imgs == book_imgs, "book/images 与 src/images 一致", f"{len(book_imgs)} 张")

    # 4) 索引无页码
    index = (SRC / "index.md").read_text(encoding="utf-8")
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

    # 5) book/ 里的相对链接与图片
    broken: list[str] = []
    if not BOOK.is_dir():
        check(False, "book/ 存在")
    else:
        check((BOOK / "index.html").is_file(), "book/index.html 存在")
        check(not list(BOOK.glob("searchindex*.js")), "搜索已关闭（无 searchindex）")
        for page in BOOK.glob("*.html"):
            parser = Refs()
            parser.feed(page.read_text(encoding="utf-8", errors="ignore"))
            for ref in parser.refs:
                if ref.startswith(("http://", "https://", "#", "mailto:", "javascript:")):
                    continue
                target = (page.parent / unquote(ref.split("#")[0].split("?")[0])).resolve()
                if ref.split("#")[0] and not target.exists():
                    broken.append(f"{page.name} -> {ref}")
    check(not broken, "所有相对链接/图片可解析", "; ".join(sorted(broken)[:5]))
    leaks = [
        p.name
        for p in BOOK.glob("*.html")
        if re.search(r"\\&lt;|\\&gt;", p.read_text(encoding="utf-8", errors="ignore"))
    ]
    check(not leaks, "转义没有留下反斜杠", ", ".join(leaks))
    ch08 = (BOOK / "ch08.html").read_text(encoding="utf-8")
    check("Option&lt;int&gt;" in ch08, "ch08 的 Option<int> 未被当标签吞掉")

    # 6) 页码交叉引用已全部改写成章链接
    page_left = [
        f"{f}:{i}"
        for f in EXPECTED
        for i, ln in enumerate((SRC / f).read_text(encoding="utf-8").splitlines(), 1)
        if re.search(r"第\s*\d+\s*页(?!面)", ln)
    ]
    check(not page_left, "正文没有残留页码", ", ".join(page_left[:5]))

    marks = [
        f"{f}:{i}"
        for f in EXPECTED
        for i, ln in enumerate((SRC / f).read_text(encoding="utf-8").splitlines(), 1)
        if re.search(r"注\s*\d+\s*[：:]|（注\s*\d+）|<sup>", ln)
    ]
    check(not marks, "没有残留的注释标记/裸 sup", ", ".join(marks[:5]))

    # 7) 每章脚注引用集合 == 定义集合，编号 1..n 连续
    fn_bad: list[str] = []
    n_defs = n_refs = 0
    for f in EXPECTED:
        txt = (SRC / f).read_text(encoding="utf-8")
        defs = sorted(int(x) for x in re.findall(r"^\[\^(\d+)\]:", txt, re.M))
        refs = sorted({int(x) for x in re.findall(r"\[\^(\d+)\](?!:)", txt)})
        n_defs += len(defs)
        n_refs += len(re.findall(r"\[\^(\d+)\](?!:)", txt))
        if defs != list(range(1, len(defs) + 1)):
            fn_bad.append(f"{f} 定义编号不连续 {defs}")
        if refs != defs:
            fn_bad.append(f"{f} refs={refs} defs={defs}")
    check(not fn_bad, f"每章脚注引用==定义（{n_defs} 定义 / {n_refs} 引用）", "; ".join(fn_bad[:4]))

    # 8) 渲染后的可见文本里没有裸 URL（脚注里的 <a> 不算裸）
    class Visible(HTMLParser):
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

    bare: list[str] = []
    for page in BOOK.glob("*.html"):
        picker = Visible()
        picker.feed(page.read_text(encoding="utf-8", errors="ignore"))
        for m in re.finditer(r"https?://\S+", "".join(picker.text)):
            bare.append(f"{page.name}: {m.group(0)[:40]}")
    check(not bare, "渲染文本里没有裸 URL", "; ".join(bare[:4]))

    # GFM 删除线：PDF 插图里的横线曾被误判成 Strikethrough，任何残留都算回归
    strike: list[str] = []
    for page in BOOK.glob("*.html"):
        html = page.read_text(encoding="utf-8", errors="ignore")
        for tag in ("del", "s"):
            n = len(re.findall(rf"<{tag}[\s>]", html))
            if n:
                strike.append(f"{page.name}: <{tag}>x{n}")
    check(not strike, "渲染结果里没有删除线 del/s", "; ".join(strike[:6]))

    # 8) 语法高亮没退化。mdBook 是客户端高亮（book.js 里 hljs.highlightBlock），
    # 构建产物里任何语言都没有 hljs span，所以这里跑随书的 highlight.js 验证。
    ch13_html = (BOOK / "ch13.html").read_text(encoding="utf-8", errors="ignore")
    hljs_assets = sorted(BOOK.glob("highlight-*.js"))
    fs_assets = sorted(BOOK.glob("theme/js/highlight-fsharp-*.js"))
    fs_src = PROJECT / "theme/js/highlight-fsharp.js"
    wired = (
        bool(hljs_assets)
        and bool(fs_assets)
        and fs_assets[0].name in ch13_html
        and "language-fsharp" in ch13_html
        and fs_src.is_file()
        and 'registerLanguage("fsharp"' in fs_src.read_text(encoding="utf-8")
    )
    node = shutil.which("node")
    if not wired:
        check(False, "hljs 能高亮 fsharp（含 sql 回归）", "语法补丁没接上或 ch13 没有 fsharp 代码块")
    elif node is None:
        check(False, "hljs 能高亮 fsharp（含 sql 回归）", "缺少 node，无法执行随书 highlight.js")
    else:
        probe = subprocess.run(
            [node, "-e", HLJS_PROBE, str(hljs_assets[0]), str(fs_assets[0])],
            capture_output=True, text=True, timeout=120,
        )
        if probe.returncode == 0:
            detail = probe.stdout.strip()
        else:
            err = [ln for ln in probe.stderr.strip().splitlines() if ln.strip()]
            detail = next((ln for ln in err if "Error" in ln), err[0] if err else "node 执行失败")
        check(probe.returncode == 0, "hljs 能高亮 fsharp（含 sql 回归）", detail[:140])


    # 21) 没有被 PDF 分页切开的代码清单（检测逻辑与生成脚本共用一套）
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from split_mdbook import find_thin_split_listings  # noqa: E402

    thin: list[str] = []
    for md in sorted(SRC.glob("*.md")):
        lines = md.read_text(encoding="utf-8").splitlines()
        for hit in find_thin_split_listings(lines):
            thin.append(f"{md.name}:{hit['a_close'] + 1} 夹层={hit['gap']}")
    check(not thin, "没有被切断的代码清单（薄夹层断块 0 处）", "; ".join(thin[:4]))


    # 22) 渲染结果里不允许出现"代码被排成列表项"：<li> 内 >=3 个 <code> 且纯文本以
    #     `|` / `let ` / `//` / `type ` / `match ` / `[<` / `{` 开头。
    #     阈值 0；白名单只放"核对 PDF 后确认原书确实是项目符号列表"的项（目前为空：
    #     17 处逐一核对 印刷页 119/202/218/240/265/267/285 后，全部是代码清单）。
    CODE_IN_LIST_WHITELIST: list[tuple[str, str]] = []
    CODE_IN_LIST_PREFIXES = ("|", "let ", "//", "type ", "match ", "[<", "{")

    def li_blocks(h: str) -> list[str]:
        return re.findall(r"<li>(.*?)</li>", h, re.S)

    code_in_list: list[str] = []
    for html_path in sorted(BOOK.glob("*.html")):
        if html_path.name == "print.html":
            continue
        h = html_path.read_text(encoding="utf-8")
        for li in li_blocks(h):
            if li.count("<code") < 3:
                continue
            text = unescape_html(re.sub(r"<[^>]+>", "", li)).strip()
            if not text.startswith(CODE_IN_LIST_PREFIXES):
                continue
            if any(html_path.name == f and text.startswith(prefix)
                   for f, prefix in CODE_IN_LIST_WHITELIST):
                continue
            code_in_list.append(f"{html_path.name}: {text[:48]}")
    check(not code_in_list, "渲染结果里没有把代码排成列表项的地方（<li> 内 ≥3 段代码 0 处）",
          "; ".join(code_in_list[:3]))


    # 23) 代码块里不允许出现超长行：被 PDF 分页拍平的清单会留下一条几百字符的单行。
    #     阈值 110；白名单只放"核对 PDF 后确认原书本来就是一行"的项（目前为空）。
    LONG_PRE_LIMIT = 110
    LONG_PRE_WHITELIST: list[tuple[str, str]] = []

    long_pre: list[str] = []
    for html_path in sorted(BOOK.glob("*.html")):
        if html_path.name == "print.html":
            continue
        h = html_path.read_text(encoding="utf-8")
        for pre in re.findall(r"<pre><code[^>]*>(.*?)</code></pre>", h, re.S):
            text = unescape_html(re.sub(r"<[^>]+>", "", pre))
            for line in text.split("\n"):
                if len(line) <= LONG_PRE_LIMIT:
                    continue
                if any(html_path.name == f and line.startswith(prefix)
                       for f, prefix in LONG_PRE_WHITELIST):
                    continue
                long_pre.append(f"{html_path.name}: len={len(line)} {line[:40]}")
    check(not long_pre, "代码块里没有超长行（<pre> 内单行 >110 字符 0 处）",
          "; ".join(long_pre[:3]))

    print()
    if fails:
        print(f"{len(fails)} 项未通过")
        return 1
    print("全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
