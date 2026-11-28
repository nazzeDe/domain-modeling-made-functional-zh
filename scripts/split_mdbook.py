#!/usr/bin/env python3
"""把 book_source_temp/output.md 拆成 mdBook 的 src/ 树。

可重复运行：每次都会覆盖 src/*.md、src/images/、src/SUMMARY.md。
源文件只读，脚本不写 book_source_temp/ 下的任何东西。

用法：python3 scripts/split_mdbook.py
"""

from __future__ import annotations

import re
import shutil
import sys
from collections.abc import Callable
from pathlib import Path

from book_data import (
    FOOTNOTE_BACKFILL,
    LISTING_RESTORES,
    OCR_ENTRY_SPLITS,
    PAGE_TO_CHAPTER,
    PHRASE_FIXES,
    SPACED_BADGES,
    STRIKE_OPS,
    TITLE_FIXES,
)

PROJECT = Path(__file__).resolve().parents[1]
SOURCE_DIR = PROJECT.parent / "book_source_temp"
SOURCE = SOURCE_DIR / "output.md"
IMAGES = SOURCE_DIR / "images"
# 手工补的插图：PDF 里是纯矢量，pymupdf4llm 没导出。book_source_temp 只读、
# src/images 每次重建，所以放项目内 assets/，构建时并进 src/images。
ASSETS = PROJECT / "assets" / "images"
SRC = PROJECT / "src"
REPORT = PROJECT / "scripts" / "page_refs.txt"

# 页码引用：, 123 / ，123 / 、123 / 123–125 / xi / xi–xii
PAGE = r"(?:\d+(?:\s*[–—−-]\s*\d+)?|[ivxlcdm]+(?:\s*[–—−-]\s*[ivxlcdm]+)?)"
PAGE_REF = re.compile(rf"(?:[，,、]\s*(?:{PAGE})(?:\s*[、，,]\s*(?:{PAGE}))*)")

FSHARP = re.compile(r"\|>|\b(?:let|type|match|fun|module|namespace|member)\b")
JSON_BLOCK = re.compile(r'^\s*[\[{][\s\S]*"[^"\n]+"\s*:\s*[\s\S]*[\]}]\s*$')
SQL_BLOCK = re.compile(r"^\s*(?:select|insert|update|delete|create\s+table)\b", re.I | re.M)
SHELL_BLOCK = re.compile(r"^\s*(?:\$ |dotnet |curl |npm |pip )", re.M)
PY_BLOCK = re.compile(r"^\s*(?:def \w+\(|import \w+|from \w+ import )", re.M)


def label_fence(body: list[str]) -> str:
    """给裸围栏猜一个语言标记，猜不准返回空串（即保持裸围栏）。"""
    text = "\n".join(body)
    head = next((ln for ln in body if ln.strip()), "")
    if head.lstrip().startswith(("{", "[")) and JSON_BLOCK.match(text):
        return "json"
    if SQL_BLOCK.search(text):
        return "sql"
    if SHELL_BLOCK.search(text) and not FSHARP.search(text):
        return "shell"
    if PY_BLOCK.search(text) and not FSHARP.search(text):
        return "python"
    if FSHARP.search(text):
        return "fsharp"
    return ""


def add_fence_langs(lines: list[str]) -> tuple[list[str], dict[str, int]]:
    out: list[str] = []
    stats = {"opened": 0, "labelled": 0, "bare": 0}
    inside = False
    body: list[str] = []
    slot = -1
    for line in lines:
        if line.lstrip().startswith("```"):
            stripped = line.strip()
            if not inside:
                inside, body, slot = True, [], -1
                stats["opened"] += 1
                if stripped == "```":
                    slot = len(out)
                    out.append(stripped)  # 先占位，闭合时按内容决定语言
                else:
                    out.append(line)
                continue
            inside = False
            if slot >= 0:
                lang = label_fence(body)
                out[slot] = "```" + lang if lang else "```"
                stats["labelled" if lang else "bare"] += 1
            out.append(stripped)
            continue
        if inside:
            body.append(line)
        out.append(line)
    return out, stats


# ---------------------------------------------------------------------------
# PDF 跨页会把一个代码清单切成两个围栏块，中间夹一行碎片（例如 `` `else` ``）。
# 这里把「薄夹层」的两块合回一个围栏：中间只隔 1–2 行、且那几行看起来是代码
# 碎片时才算，正文段落/脚注定义/图片行/索引条目一律不碰。
# check_book.py 直接复用 find_thin_split_listings()，两边不写两套判断。
# ---------------------------------------------------------------------------

FENCE_OPEN = re.compile(r"^```(\S*)\s*$")
FRAGMENT_BANNED = ("。", "！", "？", "：")
FRAGMENT_CJK = re.compile(r"[\u4e00-\u9fff]")
LIST_ITEM = re.compile(r"^(?:[-*+]\s|\d+\.\s)")


def _as_code_fragment(line: str) -> str | None:
    """像被切断的代码碎片就返回该放回代码里的文本，否则 None。"""
    s = line.strip()
    if not s or len(s) >= 60:
        return None
    if any(ch in s for ch in FRAGMENT_BANNED):
        return None
    if s.startswith(("#", "![", "[^", ">", "|")) or LIST_ITEM.match(s):
        return None
    if s.count("|") >= 2 and s.startswith("|"):
        return None  # 表格行
    wrapped = re.fullmatch(r"`([^`\n]+)`", s)
    if wrapped:
        return wrapped.group(1)
    if "`" in s or FRAGMENT_CJK.search(s):
        return None  # 中文短句是正文，不是代码
    return s


def _fence_blocks(lines: list[str]) -> list[tuple[int, int, str]]:
    """(开围栏行, 闭围栏行, 语言)，0-based，只认顶层围栏。"""
    blocks: list[tuple[int, int, str]] = []
    i, n = 0, len(lines)
    while i < n:
        if lines[i].lstrip().startswith("```"):
            m = FENCE_OPEN.match(lines[i].strip())
            lang = m.group(1) if m else ""
            j = i + 1
            while j < n and not lines[j].lstrip().startswith("```"):
                j += 1
            if j >= n:
                break
            blocks.append((i, j, lang))
            i = j + 1
        else:
            i += 1
    return blocks


def find_thin_split_listings(lines: list[str]) -> list[dict]:
    """列出被切成两块、只隔 1–2 行代码碎片的清单（0-based 下标）。"""
    blocks = _fence_blocks(lines)
    found: list[dict] = []
    for (a_open, a_close, a_lang), (b_open, b_close, b_lang) in zip(blocks, blocks[1:]):
        gap = lines[a_close + 1 : b_open]
        nonblank = [ln for ln in gap if ln.strip()]
        if not nonblank or len(nonblank) > 2:
            continue
        frags = [_as_code_fragment(ln) for ln in nonblank]
        if any(f is None for f in frags):
            continue
        found.append(
            {
                "a_open": a_open,
                "a_close": a_close,
                "b_open": b_open,
                "b_close": b_close,
                "gap": nonblank,
                "frags": frags,
                "lang": a_lang or b_lang,
            }
        )
    return found


def rejoin_split_listings(
    body: list[str], fname: str, stats: dict[str, int]
) -> list[str]:
    """把被 PDF 分页切开的清单合回一个围栏块；语言取先出现/非空的那个。"""
    lines = list(body)
    # 从左到右一次合一块、合完重新扫描：连续三块（A|B|C）被同一段薄夹层连在
    # 一起时，按原始下标一次性合并会算错位置、吃掉围栏。
    while True:
        hits = find_thin_split_listings(lines)
        if not hits:
            break
        hit = hits[0]
        a_open, a_close = hit["a_open"], hit["a_close"]
        b_open, b_close = hit["b_open"], hit["b_close"]
        merged = (
            lines[:a_close]
            + list(hit["frags"])
            + lines[b_open + 1 : b_close]
            + ["```"]
            + lines[b_close + 1 :]
        )
        if hit["lang"]:
            merged[a_open] = "```" + hit["lang"]
        lines = merged
        stats[fname] = stats.get(fname, 0) + 1
        stats["total"] = stats.get("total", 0) + 1
    return lines


BAR_AT_COL0 = re.compile(r"^\|")
MATCH_WITH = re.compile(r"\bmatch\b.*\bwith\b")


def fix_fsharp_bar_indent(
    body: list[str], fname: str, stats: dict[str, int]
) -> list[str]:
    """fsharp 围栏里顶格的 | 分支，缩到最近一条 match … with 的缩进。"""
    out: list[str] = []
    inside = False
    lang = ""
    match_indent: int | None = None
    for line in body:
        if line.lstrip().startswith("```"):
            inside = not inside
            lang = line.strip()[3:].strip() if inside else ""
            match_indent = None
            out.append(line)
            continue
        if inside and lang.startswith("fsharp"):
            stripped = line.strip()
            if BAR_AT_COL0.match(line) and match_indent is not None:
                out.append(" " * match_indent + line)
                stats[fname] = stats.get(fname, 0) + 1
                stats["total"] = stats.get("total", 0) + 1
                continue
            if stripped and not stripped.startswith("|"):
                if MATCH_WITH.search(stripped):
                    match_indent = len(line) - len(line.lstrip())
                elif not line.startswith((" ", "\t")):
                    match_indent = None
        out.append(line)
    return out


def _find_listing_span(lines: list[str], rule: dict) -> tuple[int, int]:
    first = rule["first"]
    hits = [i for i, ln in enumerate(lines) if ln.strip() == first]
    nth = rule.get("nth", 0)  # 同一行清单在章内出现多次时，指定取第几处（1-based 参数）
    if len(hits) <= nth:
        raise SystemExit(f"[restore] {rule['file']}: 找不到清单起点（第 {nth + 1} 次出现）：{first}")
    start = hits[nth]
    if rule.get("single"):
        return start, start
    end = None
    for j in range(start + 1, len(lines)):
        if lines[j].strip() == rule["last"]:
            end = j
            break
    if end is None:
        raise SystemExit(f"[restore] {rule['file']}: 找不到清单终点：{rule['last']}")
    if rule.get("close_fence"):
        k = end + 1
        while k < len(lines) and lines[k].strip() != "```":
            k += 1
        if k >= len(lines):
            raise SystemExit(f"[restore] {rule['file']}: 清单缺少收尾围栏")
        end = k
    if rule.get("extend_to_fence"):
        k = start
        while k >= 0 and not lines[k].strip().startswith("```"):
            k -= 1
        if k < 0:
            raise SystemExit(f"[restore] {rule['file']}: 清单前没有开围栏")
        start = k
        m = end + 1
        while m < len(lines) and not lines[m].strip().startswith("```"):
            m += 1
        if m >= len(lines):
            raise SystemExit(f"[restore] {rule['file']}: 清单后没有收围栏")
        end = m
    return start, end


def restore_flattened_listings(
    body: list[str], fname: str, stats: dict[str, int]
) -> list[str]:
    """把被拍成列表项的清单收回一个围栏块（必须在 convert_footnotes 之后跑）。"""
    out = body[:]
    for rule in LISTING_RESTORES.get(fname, ()):
        start, end = _find_listing_span(out, rule)
        out[start:end + 1] = rule["body"].strip("\n").split("\n")
        stats[fname] = stats.get(fname, 0) + 1
        stats["total"] = stats.get("total", 0) + 1
    return out


# 正文里 <int>/<T>/<kg> 这类伪泛型会被 Markdown 当成 HTML 内联标签，
# pulldown-cmark 自动补 </int>，原文字符被吞掉（Option<int> 只剩 Option）。
# 只保留书里真正用到的行内标签，其余一律转义；代码围栏、行内代码不动。
INLINE_TAGS = {"sup", "mark"}
TAG_LIKE = re.compile(r"<(/)([A-Za-z][A-Za-z0-9]*)([^<>\n]*?)>|<([A-Za-z][A-Za-z0-9]*)([^<>\n]*?)>")
CODE_SPAN = re.compile(r"`+[^`\n]*?`+")


def _escape_tag(m: re.Match[str]) -> str:
    tag = (m.group(2) or m.group(4) or "").lower()
    if tag in INLINE_TAGS:
        return m.group(0)
    return m.group(0).replace("<", "\\<", 1)[:-1] + "\\>"


def escape_angle_tags(line: str) -> str:
    """把非白名单的 <tag> 转义，跳过行内代码。"""
    out: list[str] = []
    pos = 0
    for m in CODE_SPAN.finditer(line):
        out.append(TAG_LIKE.sub(_escape_tag, line[pos : m.start()]))
        out.append(m.group(0))
        pos = m.end()
    out.append(TAG_LIKE.sub(_escape_tag, line[pos:]))
    return "".join(out)


def escape_outside_fences(lines: list[str]) -> list[str]:
    out: list[str] = []
    inside = False
    for line in lines:
        if line.lstrip().startswith("```"):
            inside = not inside
            out.append(line)
            continue
        out.append(line if inside else escape_angle_tags(line))
    return out


PAGE_NO = re.compile(r"第\s*(\d+)\s*页")
# 后面紧跟（8 字以内）出现"图"的，是图引用
FIGURE_REF = re.compile(r"第\s*(\d+)\s*页(?=[^，。；：\n]{0,8}?图)")
NAMED_CHAPTER = re.compile(
    r"第\s*\d+\s*章|《[^》]{1,20}》一章|[“\"][^”\"]{1,20}[”\"]一章|\*[^*\n]{1,40}\*一章"
)
NAMED_SECTION = re.compile(
    r"(?:\*[^*\n]{1,40}\*|[“\"][^”\"\n]{1,40}[”\"])"
    r"\s*[（(]?\s*(?:[，,]\s*)?(?:见|参见)?\s*第\s*\d+\s*页"
    r"|第\s*\d+\s*页的[“\"]"
)


def ch_link(n: int) -> str:
    return f"[第 {n} 章](ch{n:02d}.md)"


def _fix_line(line: str, current: int, fname: str, stats: dict[str, int]) -> str:
    def target(page: str) -> int | None:
        return PAGE_TO_CHAPTER.get(int(page))

    def sub_figure(m: re.Match[str]) -> str:
        ch = target(m.group(1))
        if ch is None:
            return m.group(0)
        stats["figure"] += 1
        return "本章" if ch == current else ch_link(ch)

    line = FIGURE_REF.sub(sub_figure, line)
    if NAMED_CHAPTER.search(line):
        hits = len(PAGE_NO.findall(line))
        for _ in range(hits):
            stats["chapter"] += 1
        line = re.sub(r"[（(]\s*(?:见|参见)?\s*第\s*\d+\s*页\s*[）)]", "", line)
        line = re.sub(r"[，,]\s*(?:见|参见)?\s*第\s*\d+\s*页", "", line)
        line = re.sub(r"第\s*\d+\s*页的", "", line)
        line = re.sub(r"第\s*\d+\s*页", "", line)
    elif NAMED_SECTION.search(line):
        hits = len(PAGE_NO.findall(line))
        for _ in range(hits):
            stats["section"] += 1
        line = re.sub(r"[，,]\s*(?:见|参见)\s*第\s*\d+\s*页", "", line)
        line = re.sub(r"[，,]\s*第\s*\d+\s*页", "", line)
        line = re.sub(r"[（(]\s*(?:见|参见)?\s*第\s*\d+\s*页\s*[）)]", "", line)
        line = re.sub(r"第\s*\d+\s*页的(?=[“\"])", "", line)
        line = re.sub(r"第\s*\d+\s*页", "", line)
    else:
        def sub_plain(m: re.Match[str]) -> str:
            ch = target(m.group(1))
            if ch is None:
                return m.group(0)
            stats["plain"] += 1
            return "本章" if ch == current else ch_link(ch)

        line = PAGE_NO.sub(sub_plain, line)

    for old, new in TITLE_FIXES.get(fname, ()):
        line = line.replace(old, new)
    for old, new in PHRASE_FIXES.get(fname, ()):
        line = line.replace(old, new)
    return line


def strip_strike_debris(
    body: list[str], fname: str, stats: dict[str, int]
) -> list[str]:
    pending = list(STRIKE_OPS.get(fname, []))
    out: list[str] = []
    in_code = False
    for line in body:
        if line.lstrip().startswith("```"):
            in_code = not in_code
        drop = False
        extra: list[str] = []
        if not in_code:
            for i, (sig, repl) in enumerate(pending):
                if sig in line:
                    pending.pop(i)
                    if repl is None:
                        drop = True
                        stats["drop"] += 1
                    else:
                        parts = repl.split("\n")
                        line = parts[0]
                        extra = parts[1:]
                        stats["replace"] += 1
                    break
            else:
                if "~~" in line:  # 通用防御：别的书踩同一个坑时至少不划掉文字
                    line = line.replace("~~", "")
                    stats["marker"] += 1
        if not drop:
            out.append(line)
            out.extend(extra)
    if pending:
        raise SystemExit(f"{fname}: 删除线碎片签名没匹配到，源文件变了？{pending!r}")
    return out


def fix_page_refs(
    body: list[str], chapter_no: int, fname: str, stats: dict[str, int]
) -> list[str]:
    """把"第 N 页"换成"本章 / [第 X 章](chXX.md)"，图引用保留"图"。"""
    return [
        _fix_line(line, chapter_no, fname, stats) if PAGE_NO.search(line) else line
        for line in body
    ]


# ---------------------------------------------------------------- 脚注
#
# 原译文把页尾注释写成"注 N：URL"或"1. URL"列表项，正文里留下裸数字角标。
# 这里统一转成 mdBook（pulldown-cmark）原生脚注：[^N] + [^N]: <URL>。
# 注意执行顺序：必须在 escape_angle_tags 之后，否则 <URL> 的尖括号会被转义。

DEF_NOTE = re.compile(r"^\s*注\s*(\d+)\s*[：:]\s*(\S+)\s*$")
DEF_LIST = re.compile(r"^\s*(\d+)\.\s+(https?://\S+)\s*$")
URL_TAIL = re.compile(r"[，。、；;）)\s]+$")

CODE_SPLIT = re.compile(r"(`+[^`\n]*?`+)")
# 裸数字角标：紧跟在非空白字符后，后面是空白/标点；
# 编号必须在本章定义集合里，否则可能误伤 C4、F# 4.1、add1 之类正文。
ATTACHED_BADGE = re.compile(r"(?<=[^\s\d])(\d+)(?=[\s。，、）)*（]|$)")


def _map_outside_code(line: str, fn: Callable[[str], str]) -> str:
    """只对行内代码以外的片段应用 fn。"""
    parts = CODE_SPLIT.split(line)
    return "".join(p if i % 2 else fn(p) for i, p in enumerate(parts))


def _convert_badges(
    line: str, defs: dict[int, str], refs: set[int], fname: str, stats: dict[str, int]
) -> str:
    def noteref(m: re.Match[str]) -> str:
        n = int(m.group(1))
        if n not in defs:
            return m.group(0)
        refs.add(n)
        stats["note_badge"] += 1
        return f"[^{n}]"

    def sup(m: re.Match[str]) -> str:
        n = int(m.group(1))
        if n not in defs:
            return m.group(0)
        refs.add(n)
        stats["sup_badge"] += 1
        return f"[^{n}]"

    line = _map_outside_code(line, lambda s: re.sub(r"（注\s*(\d+)）", noteref, s))
    line = _map_outside_code(line, lambda s: re.sub(r"<sup>(\d+)</sup>", sup, s))

    for old, new, n in SPACED_BADGES.get(fname, ()):
        if old in line:
            line = line.replace(old, new)
            refs.add(n)
            stats["bare_badge"] += 1

    def attached(text: str) -> str:
        def repl(m: re.Match[str]) -> str:
            n = int(m.group(1))
            if n not in defs:
                return m.group(0)
            before = text[: m.start()]
            word = re.search(r"[A-Za-z_][A-Za-z0-9_]*$", before)
            if (word.group(0) if word else "") + m.group(1) in {"C4", "add1"}:
                return m.group(0)
            if before.endswith(".") and len(before) > 1 and before[-2].isdigit():
                return m.group(0)  # 4.1 / 1.5 这类版本号与小数
            if text[m.end() : m.end() + 6].startswith(" 是 int"):
                return m.group(0)  # "例如，1 是 int 类型的成员"
            refs.add(n)
            stats["bare_badge"] += 1
            return f"[^{n}]"

        return ATTACHED_BADGE.sub(repl, text)

    return _map_outside_code(line, attached)


def convert_footnotes(
    body: list[str], fname: str, stats: dict[str, int]
) -> list[str]:
    defs: dict[int, str] = {}
    out: list[str] = []
    is_def: list[bool] = []
    for line in body:
        m = DEF_NOTE.match(line) or DEF_LIST.match(line)
        if m:
            n, url = int(m.group(1)), URL_TAIL.sub("", m.group(2))
            defs[n] = url
            out.append(f"[^{n}]: <{url}>")
            is_def.append(True)
            stats["def"] += 1
        else:
            out.append(line)
            is_def.append(False)

    for n, url in FOOTNOTE_BACKFILL.get(fname, {}).items():
        if n not in defs:
            defs[n] = url
            out.append(f"[^{n}]: <{url}>")
            is_def.append(True)
            stats["backfill"] += 1

    refs: set[int] = set()
    if fname == "ch13.md":
        # 脚注 2 被译文排成了一个孤立的列表项
        kept = [(ln, d) for ln, d in zip(out, is_def) if ln.strip() != "- 2)"]
        out = [ln for ln, _ in kept]
        is_def = [d for _, d in kept]
        out = [ln.replace("（BOGOF）", "（BOGOF）[^2]") for ln in out]
        refs.add(2)
        stats["bare_badge"] += 1
    inside = False
    for i, line in enumerate(out):
        if line.lstrip().startswith("```"):
            inside = not inside
            continue
        if inside or is_def[i] or line.startswith("#"):
            continue
        out[i] = _convert_badges(line, defs, refs, fname, stats)

    unused = set(defs) - refs
    if unused:  # mdBook 会静默丢弃没人引用的定义，这里直接删掉并计数
        kept = []
        for line, d in zip(out, is_def):
            m = re.match(r"^\[\^(\d+)\]:", line) if d else None
            if m and int(m.group(1)) in unused:
                continue
            kept.append(line)
        out = kept
        stats["dropped_defs"] += len(unused)
        defs = {n: u for n, u in defs.items() if n in refs}

    missing = sorted(refs - set(defs))
    if missing:
        raise SystemExit(f"{fname}: 角标 {missing} 没有定义")

    labels = sorted(defs)
    if labels != list(range(1, len(labels) + 1)):
        raise SystemExit(f"{fname}: 脚注编号不连续 {labels}")
    return out


def split_sections(lines: list[str]) -> list[tuple[str, int, int]]:
    """按一级标题切段，返回 (标题, 起始行, 结束行) —— 0-based，左闭右开。"""
    heads = [
        (i, ln[2:].strip())
        for i, ln in enumerate(lines)
        if ln.startswith("# ")
    ]
    if not heads:
        raise SystemExit("output.md 里没有一级标题")
    sections: list[tuple[str, int, int]] = []
    if heads[0][0] > 0:
        sections.append(("封面", 0, heads[0][0]))
    for idx, (start, title) in enumerate(heads):
        end = heads[idx + 1][0] if idx + 1 < len(heads) else len(lines)
        sections.append((title, start, end))
    return sections


def strip_page_refs(text: str) -> list[str]:
    """删掉索引行里的页码，按原分隔拆成词条列表。"""
    marked = PAGE_REF.sub("\x00", text).replace("；", "\x00").replace(";", "\x00")
    chunks = [c.strip(" \t，,、；;：") for c in marked.split("\x00")]
    out: list[str] = []
    for c in chunks:
        if not c or re.fullmatch(r"[\s,，、；;]*", c):
            continue
        c = c.replace(", ", "，")  # OCR 留下的英文逗号分隔符
        out.extend(OCR_ENTRY_SPLITS.get(c, [c]))
    return out


def build_index(lines: list[str], start: int, end: int) -> list[str]:
    # 索引止于致谢/广告页
    body = lines[start:end]
    for i, ln in enumerate(body):
        if ln.startswith("#### 谢谢"):
            body = body[:i]
            break
    out: list[str] = []
    group: str | None = None
    seen: set[str] = set()
    entries: list[str] = []

    def flush() -> None:
        nonlocal entries
        if group is None:
            return
        if not entries:
            return
        out.append(f"## {group}")
        out.append("")
        out.extend(f"- {e}" for e in entries)
        out.append("")
        entries = []

    for raw in body:
        line = raw.rstrip()
        if line.startswith("## "):
            flush()
            heading = PAGE_REF.sub("", line[3:]).strip(" ，,、；;：")
            if not heading:
                group = None
                continue
            group = heading
            seen = set()
            continue
        if not line.strip():
            continue
        if group is None:
            continue
        for entry in strip_page_refs(line):
            if entry in seen:
                continue
            seen.add(entry)
            entries.append(entry)
    flush()
    return out


STATS = {
    "fence": {"opened": 0, "labelled": 0, "bare": 0},
    "page": {"chapter": 0, "section": 0, "figure": 0, "plain": 0},
    "fn": {"def": 0, "backfill": 0, "dropped_defs": 0,
           "note_badge": 0, "sup_badge": 0, "bare_badge": 0},
    "strike": {"drop": 0, "replace": 0, "marker": 0},
    "rejoin": {},
    "indent": {},
    "restore": {},
}


def render(body: list[str], chapter_no: int | None, fname: str) -> list[str]:
    """一章的正文：页码 → 围栏语言 → 合并断块 → 缩进 → 转义 → 删除线碎片。

    合并与缩进必须在 escape_outside_fences 之前：夹层碎片要按原字符进围栏。
    """
    if chapter_no is not None:
        body = fix_page_refs(body, chapter_no, fname, STATS["page"])
    body, fence = add_fence_langs(body)
    for k, v in fence.items():
        STATS["fence"][k] += v
    body = rejoin_split_listings(body, fname, STATS["rejoin"])
    body = fix_fsharp_bar_indent(body, fname, STATS["indent"])
    body = escape_outside_fences(body)
    return strip_strike_debris(body, fname, STATS["strike"])


def write_cover(body: list[str]) -> None:
    # 封面唯一的注释是行内 pragprog 链接，走脚注；定义必须在转义之后再写，
    # 否则 <…> 会被转义。封面没有自己的一级标题，补一个当页面标题。
    text = "\n".join(body).strip()
    text = text.replace(" _https://pragprog.com_", "[^1]").replace("_https://pragprog.com_", "[^1]")
    (SRC / "cover.md").write_text(
        "# 领域建模：函数式方法\n\n" + text + "\n\n[^1]: <https://pragprog.com>\n",
        encoding="utf-8",
    )


def copy_images() -> None:
    if (SRC / "images").exists():
        shutil.rmtree(SRC / "images")
    shutil.copytree(IMAGES, SRC / "images")
    for extra in sorted(ASSETS.glob("*.png")):
        shutil.copy2(extra, SRC / "images" / extra.name)


def write_summary(chapters: list[tuple[str, str, str]]) -> None:
    summary = ["# Summary", "", "[封面](cover.md)", "[前言](foreword.md)", ""]
    parts: list[str] = []
    for _f, _t, part in chapters:
        if part and part not in parts:
            parts.append(part)
    for part in parts:
        summary += [f"# {part}", ""]
        summary += [f"- [{t}]({f})" for f, t, p in chapters if p == part]
        summary.append("")
    summary += ["# 索引", "", "[索引](index.md)", ""]
    (SRC / "SUMMARY.md").write_text("\n".join(summary), encoding="utf-8")


def write_page_report(chapters: list[tuple[str, str, str]]) -> list[str]:
    """把 src 里残留的"第 N 页"逐条记进 page_refs.txt（只报告不改）。"""
    report: list[str] = []
    for fname, _t, _p in chapters + [("foreword.md", "前言", "")]:
        for i, ln in enumerate((SRC / fname).read_text(encoding="utf-8").splitlines(), 1):
            for m in re.finditer(r"[^。；\n]*第\s*\d+\s*页[^。；\n]*", ln):
                if snippet := m.group(0).strip():
                    report.append(f"{fname}:{i}: {snippet}")
    REPORT.write_text("\n".join(report) + "\n", encoding="utf-8")
    return report


def print_stats(n_lines: int, n_sections: int, chapters: list, index_lines: list[str], report: list) -> None:
    fence, page, fn = STATS["fence"], STATS["page"], STATS["fn"]
    print(f"source lines       : {n_lines}")
    print(f"h1 sections        : {n_sections}")
    print(f"chapter files      : {len(chapters)} + cover/foreword/index = {len(chapters) + 3}")
    print(f"parts              : {sorted({p for _f, _t, p in chapters if p})}")
    print(f"fences opened      : {fence['opened']} labelled={fence['labelled']} bare={fence['bare']}")
    print(f"images copied      : {len(list((SRC / 'images').iterdir()))}")
    print(f"index groups/items : {sum(1 for l in index_lines if l.startswith('## '))} / "
          f"{sum(1 for l in index_lines if l.startswith('- '))}")
    print(f"page refs reported : {len(report)} residual -> {REPORT.relative_to(PROJECT)}")
    print(f"page refs fixed    : {page}")
    print(f"footnotes          : defs={fn['def']} backfill={fn['backfill']} cover=1 "
          f"dropped={fn['dropped_defs']}")
    print(f"footnote badges    : attached={fn['bare_badge']} note={fn['note_badge']} sup={fn['sup_badge']}")
    print(f"strike debris      : drop={STATS['strike']['drop']} replace={STATS['strike']['replace']} "
          f"markers-stripped={STATS['strike']['marker']}")
    for label, key in (("restored listings", "restore"), ("rejoined listings", "rejoin"),
                       ("fsharp bar indent", "indent")):
        per_file = {k: v for k, v in sorted(STATS[key].items()) if k != "total"}
        print(f"{label:<19}: {STATS[key].get('total', 0)} {per_file}")


def main() -> int:
    lines = SOURCE.read_text(encoding="utf-8").splitlines()
    sections = split_sections(lines)
    SRC.mkdir(parents=True, exist_ok=True)

    current_part = ""
    chapters: list[tuple[str, str, str]] = []  # (file, title, part)
    index_lines: list[str] = []
    for title, start, end in sections:
        if title == "索引":
            index_lines = build_index(lines, start, end)
            continue
        if re.match(r"第.+部分\s*", title):
            current_part = title
            continue
        chapter_no = int(re.search(r"第(\d+)章", title).group(1)) if title.startswith("第") and "章" in title else None
        fname = (
            f"ch{chapter_no:02d}.md" if chapter_no is not None
            else "foreword.md" if title == "前言"
            else "cover.md"
        )
        body = render(lines[start:end], chapter_no, fname)
        if title == "封面":
            write_cover(body)
            continue
        if chapter_no is None and title != "前言":
            raise SystemExit(f"未识别的一级标题：{title!r}")
        body = convert_footnotes(body, fname, STATS["fn"])
        if chapter_no is not None:
            chapters.append((fname, title, current_part))
            body = restore_flattened_listings(body, fname, STATS["restore"])
        (SRC / fname).write_text("\n".join(body).strip() + "\n", encoding="utf-8")

    (SRC / "index.md").write_text(
        "# 索引\n\n" + "\n".join(index_lines).strip() + "\n", encoding="utf-8"
    )
    n_rules = sum(map(len, LISTING_RESTORES.values()))
    if STATS["restore"].get("total", 0) != n_rules:
        raise SystemExit(
            f"[restore] 只复原了 {STATS['restore'].get('total', 0)} 处清单，应为 {n_rules} 处"
        )
    hits = STATS["strike"]["drop"] + STATS["strike"]["replace"]
    if hits != 4:
        raise SystemExit(f"删除线碎片定点处理命中 {hits} 处，应为 4 处 —— 源文件变了？")
    copy_images()
    write_summary(chapters)
    report = write_page_report(chapters)
    print_stats(len(lines), len(sections), chapters, index_lines, report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
