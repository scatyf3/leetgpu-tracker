#!/usr/bin/env python3
"""
把文档站(ai-infra-inferview)上已经写过题解的 LeetGPU 题(docs/leetgpu/*.md, frontmatter 里有
`leetgpu: [题号]`)导进看板: 每题建好文件夹, 页面里的解法代码落成 .py, 页面正文落成 note.md。

    python dashboard/import_docs.py                       # 预览, 不写盘
    python dashboard/import_docs.py --write               # 真写
    python dashboard/import_docs.py --docs PATH --write   # 文档目录不在默认位置时

--docs 默认是和本仓库并排的 ../ai-infra-inferview/docs/leetgpu。页面路径和 git 日期都相对文档站仓库算。

规则:
- 文件夹没有就走 scaffold.create_problem(联网抓题面 + starter; 离线也照建, 只是没题面)。
- 页面里每个含 `def solve(` 的 ```python 代码块是一份解法: 第一份 torch 叫 sol.py,
  第一份 triton 叫 sol_triton.py, 再多的依次 sol_2.py / sol_triton_2.py。
  文档里的块常是片段, 落盘前补齐成能跑的文件(complete):
    · 调了本块没定义的 kernel(`foo[grid](...)`)→ 从页面别的块里把 `def foo` 连装饰器一起搬过来
      (优先取它前面最近的那个定义, 页面讲 v1 → v2 时同名 kernel 会出现多次);
    · 用到 torch / triton / tl 却没 import → 在开头补上。
  **只覆盖还是 starter 原样、或者跟本脚本导出来的一字不差的文件**, 自己改过的一律不动 —— 可以反复跑;
  页面改了 / 规则改了, 再跑一遍就更新。
- note.md 还只有标题那一行时, 换成页面正文(去掉 frontmatter), 开头注明出处。
- meta.json: 有解法的 status 记 solved; doc 记页面路径(详情页标题旁显示)。
- 日志: 页面第一次进 git 的那天, 当作这题建档 + 第一次做完的日子 ——
  edits.jsonl 补一条 exists, attempts.jsonl 补一条 kind=new, 都带 "src": "git"。
  这题在日志里已经有行了就不补(反复跑不会叠)。
"""
from __future__ import annotations

import ast
import json
import re
import subprocess
import sys
from pathlib import Path

import scaffold
from server import (ATTEMPT_LOG, EDIT_LOG, append_jsonl, read_jsonl, read_meta, sol_lang, write_meta)

DEFAULT_DOCS = scaffold.ROOT.parent / "ai-infra-inferview" / "docs" / "leetgpu"
REPO = DOCS = Path()          # main() 里按 --docs 定: DOCS = 文档目录, REPO = 它所在的 git 仓库根
FM_RE = re.compile(r"^---\n(.*?)\n---\n", re.S)
BLOCK_RE = re.compile(r"^```python\n(.*?)^```", re.S | re.M)


def frontmatter_ids(text: str) -> list[int]:
    m = FM_RE.match(text)
    if not m:
        return []
    hit = re.search(r"^leetgpu:\s*\[([^\]]*)\]", m.group(1), re.M)
    return [int(x) for x in re.findall(r"\d+", hit.group(1))] if hit else []


def body_of(text: str) -> str:
    m = FM_RE.match(text)
    return text[m.end():].lstrip("\n") if m else text


def defs_of(code: str) -> dict[str, str]:
    """块里顶层函数的源码(连装饰器)。片段 parse 不了就当没有。"""
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return {}
    lines = code.splitlines()
    out = {}
    for n in tree.body:
        if isinstance(n, ast.FunctionDef) and n.name != "solve":
            first = min([n.lineno] + [d.lineno for d in n.decorator_list])
            out[n.name] = "\n".join(lines[first - 1:n.end_lineno])
    return out


IMPORTS = [
    ("torch", r"(?<![\w.])torch\.", "import torch"),
    ("triton", r"(?<![\w.])triton\.", "import triton"),
    ("tl", r"(?<![\w.])tl\.", "import triton.language as tl"),
]


def complete(code: str, blocks: list[str], at: int) -> str:
    """把第 at 块补齐: 缺的 kernel 从别的块搬, 缺的 import 补上。"""
    have = defs_of(code)
    called = re.findall(r"(?<![\w.])([A-Za-z_]\w*)\s*\[[^\]]*\]\s*\(", code)   # foo[grid](...)
    order = list(range(at - 1, -1, -1)) + list(range(at + 1, len(blocks)))     # 先往前找最近的
    extra = []
    for name in dict.fromkeys(called):
        if name in have or re.search(rf"^\s*{name}\s*=", code, re.M):
            continue
        for j in order:
            src = defs_of(blocks[j]).get(name)
            if src:
                extra.append(src)
                break
    body = "\n\n\n".join(extra + [code.rstrip("\n")]) if extra else code.rstrip("\n")
    imp = []
    for mod, use, line in IMPORTS:
        if re.search(use, body) and not re.search(rf"^\s*{re.escape(line)}\s*$", body, re.M) \
                and not (mod == "tl" and re.search(r"^\s*import\s+triton\.language\s+as\s+tl", body, re.M)):
            imp.append(line)
    return ("\n".join(imp) + "\n\n\n" if imp else "") + body + "\n"


def solutions_of(text: str) -> list[tuple[str, str, str]]:
    """[(文件名, 补齐后的代码, 原块)]。只收完整解法(有 def solve), 讲解用的片段不收。"""
    blocks = BLOCK_RE.findall(body_of(text))
    out, n = [], {"torch": 0, "triton": 0}
    for i, raw in enumerate(blocks):
        if "def solve(" not in raw:
            continue
        code = complete(raw, blocks, i)
        lang = sol_lang("x.py", code)
        n[lang] = n.get(lang, 0) + 1
        base = "sol" if lang == "torch" else "sol_triton"
        out.append((f"{base}.py" if n[lang] == 1 else f"{base}_{n[lang]}.py", code, raw.rstrip("\n") + "\n"))
    return out


def git_added(path: Path) -> tuple[str, int] | None:
    """(日期, 时间戳): 这个文件第一次进 git 的那个 commit。"""
    p = subprocess.run(["git", "log", "--diff-filter=A", "--follow", "--format=%ad %at", "--date=short",
                        "--", str(path)], cwd=REPO, capture_output=True, text=True)
    lines = p.stdout.split()
    return (lines[-2], int(lines[-1])) if len(lines) >= 2 else None


def is_pristine(f: Path, starters: dict, ours: set[str]) -> bool:
    """还是 scaffold 建出来的样子, 或者跟本脚本(新旧规则)导出来的一字不差 = 可以覆盖。"""
    if not f.exists():
        return True
    c = f.read_text(encoding="utf-8")
    start = starters.get("pytorch")
    return c.strip() == "" or c in ours or (bool(start) and c == start.rstrip("\n") + "\n" + scaffold.SELFTEST)


def main(write: bool, docs: Path):
    global REPO, DOCS
    DOCS = docs.resolve()
    if not DOCS.is_dir():
        sys.exit(f"✗ 找不到文档目录 {DOCS} —— 用 --docs 指给我 ai-infra-inferview/docs/leetgpu")
    top = subprocess.run(["git", "-C", str(DOCS), "rev-parse", "--show-toplevel"], capture_output=True, text=True)
    REPO = Path(top.stdout.strip()) if top.returncode == 0 else DOCS.parent.parent
    edits, attempts = read_jsonl(EDIT_LOG), read_jsonl(ATTEMPT_LOG)
    has_exists = {e.get("id") for e in edits if e.get("field") == "exists"}
    has_attempt = {a.get("id") for a in attempts}
    new_edits, new_attempts = [], []
    for page in sorted(DOCS.glob("*.md")):
        text = page.read_text(encoding="utf-8")
        ids = frontmatter_ids(text)
        if not ids:
            continue
        sols = solutions_of(text)
        added = git_added(page)
        rel = page.relative_to(REPO).as_posix()
        for pid in ids:
            folder = scaffold.find_folder(pid)
            act = []
            if folder is None:
                act.append("建文件夹")
                if write:
                    try:
                        r = scaffold.create_problem(str(pid))
                    except scaffold.ScaffoldError as e:
                        print(f"✗ #{pid} ({rel}): {e}")
                        continue
                    folder = scaffold.PROBLEMS / r["folder"]
            starters = {}
            if folder is not None and (folder / "starters.json").exists():
                starters = json.loads((folder / "starters.json").read_text(encoding="utf-8"))
            # 本脚本导出过的东西(原块 = 旧规则, 补齐后 = 新规则): 认得出来就能放心覆盖 / 挪名
            ours = {raw for _, _, raw in sols} | {code for _, code, _ in sols}
            names = {name for name, _, _ in sols}
            if folder is not None:
                for f in sorted(folder.glob("sol*.py")):
                    if f.name not in names and f.read_text(encoding="utf-8") in ours:
                        act.append(f"删旧 {f.name}")       # 规则改了文件名(比如 torch → triton)
                        if write:
                            f.unlink()
            for name, code, _ in sols:
                f = (folder or Path("/nonexistent")) / name
                if folder is not None and f.exists() and f.read_text(encoding="utf-8") == code:
                    continue
                if folder is None or is_pristine(f, starters, ours):
                    act.append(name)
                    if write:
                        f.write_text(code, encoding="utf-8")
            note = (folder / "note.md") if folder else None
            if note is None or not note.exists() or len(note.read_text(encoding="utf-8").strip().splitlines()) <= 1:
                act.append("note.md")
                if write:
                    note.write_text(f"> 题解页: `{rel}`\n\n{body_of(text)}", encoding="utf-8")
            if write and folder is not None:
                meta = read_meta(folder.name)
                if sols and meta.get("status") in (None, "todo", "idea"):
                    meta["status"] = "solved"
                meta["doc"] = rel
                write_meta(folder.name, meta)
            if added and pid not in has_exists:
                new_edits.append({"ts": added[1], "date": added[0], "id": pid, "field": "exists",
                                  "from": None, "to": True, "src": "git"})
                has_exists.add(pid)
                act.append(f"建档 {added[0]}")
            if added and sols and pid not in has_attempt:
                new_attempts.append({"ts": added[1], "date": added[0], "id": pid, "kind": "new", "fam": None,
                                     "born": added[0], "seen": False, "src": "git"})
                has_attempt.add(pid)
                act.append(f"打卡 {added[0]}")
            print(f"#{pid:<4} {rel:<70} {' · '.join(act) or '(已是最新)'}")
    if write:
        # 日志按时间顺序追加: 时间轴回放是按 ts 排的, 但 folder_born 取的是写入顺序的第一条
        append_jsonl(EDIT_LOG, sorted(new_edits, key=lambda r: r["ts"]))
        append_jsonl(ATTEMPT_LOG, sorted(new_attempts, key=lambda r: r["ts"]))
        print(f"\n写了 {len(new_edits)} 条 edits / {len(new_attempts)} 条 attempts。看板点 ↻ Sync 或重启 server。")
    else:
        print("\n(预览, 没写盘。加 --write 真写)")


if __name__ == "__main__":
    args = sys.argv[1:]
    docs = Path(args[args.index("--docs") + 1]) if "--docs" in args else DEFAULT_DOCS
    main("--write" in args, docs)
