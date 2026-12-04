#!/usr/bin/env python3
"""
给一个 LeetGPU 题号或题名, 把一道新题落到磁盘上:

    problems/<编号>. <标题>/
      problem.html   ← LeetGPU 题面(spec, 带 \\( \\) / \\[ \\] 公式, 前端用 KaTeX 渲染)
      starters.json  ← 官方各语言的 starter code(pytorch / triton / cuda), 「+ 新解法」时拿来当模板
      sol.py         ← PyTorch starter + 文件末尾的自测骨架(▶ 运行 跑的就是它)
      note.md        ← 只有一行标题
      meta.json      ← status: todo, difficulty 来自 LeetGPU, 标签留空

看板上点一道还没建文件夹的题(那个 + 方块)会调这里(POST /api/problems)。命令行也能直接用:

    python dashboard/scaffold.py 12
    python dashboard/scaffold.py "multi-head attention"
    python dashboard/scaffold.py --refetch     # 补抓所有题缺的 problem.html / starters.json

problem.html / starters.json 是 LeetGPU 的原文, 不进 git: clone 下来先跑一遍 --refetch。

题目清单是 https://api.leetgpu.com/api/v1/challenges, 缓存成 .lgpu_index.json, 一周重抓;
拿不到就退回仓库里那份快照 dashboard/web/src/data/challenges.json。
"""
from __future__ import annotations

import json
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent                         # leetgpu-tracker/
PROBLEMS = ROOT / "problems"               # 每题一个文件夹
SNAPSHOT = HERE / "web" / "src" / "data" / "challenges.json"   # 随仓库带的清单快照(前端也 import 它)
INDEX_CACHE = HERE / ".lgpu_index.json"
API = "https://api.leetgpu.com/api/v1/challenges"
INDEX_TTL = 7 * 24 * 3600
UA = {"User-Agent": "Mozilla/5.0 (leetgpu-tracker local script)"}
FOLDER_RE = re.compile(r"^(\d+)\.\s*(.+)$")
BAD_TITLE_CHARS = re.compile(r"[/\\:*?\"<>|]")
# starter 里只留这三种: 本地 ▶ 运行 只认 PyTorch, Triton / CUDA 留着给「+ 新解法」当模板
STARTER_LANGS = ("pytorch", "triton", "cuda")

SELFTEST = '''

if __name__ == "__main__":
    # ▶ 运行 跑的就是这一段。DEVICE / check 由看板的启动器(dashboard/run_sol.py)提供:
    # 本机没 NVIDIA GPU 时 DEVICE = "cpu", torch 解法照样能对答案。照题面的 Example 填:
    #   x = torch.tensor([1.0, 2.0], device=DEVICE)
    #   out = torch.empty(2, device=DEVICE)
    #   solve(x, out, 2)
    #   check(out, torch.tensor([2.0, 4.0]))
    pass
'''


class ScaffoldError(Exception):
    """能直接甩给用户看的失败原因(网络挂了、题号不存在、题名有歧义……)。"""


def slug_of(title: str) -> str:
    """和 leetgpu.com 前端路由同一个规则。"""
    return re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")


def url_of(title: str) -> str:
    return f"https://leetgpu.com/challenges/{slug_of(title)}"


def _get(url: str, timeout: int = 25):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


# ------------------------------------------------------------------ 清单 ----
def _norm(c: dict) -> dict:
    """API 的一行 / 快照的一行 -> {id, title, difficulty, access}。"""
    return {
        "id": int(c["id"]),
        "title": c.get("title") or "",
        "difficulty": (c.get("difficultyLevel") or c.get("difficulty") or "").lower(),
        "access": c.get("accessTier") or c.get("access") or "",
    }


def load_index(force: bool = False) -> list[dict]:
    """[{id, title, difficulty, access}], 按 id 升序。缓存一周, 联网失败退回过期缓存 / 仓库快照。"""
    if not force and INDEX_CACHE.exists() and time.time() - INDEX_CACHE.stat().st_mtime < INDEX_TTL:
        try:
            return json.loads(INDEX_CACHE.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            pass                                  # 缓存坏了就当没有, 重抓
    try:
        raw = _get(API)
        out = sorted((_norm(c) for c in raw.get("challenges", [])), key=lambda c: c["id"])
        if out:
            INDEX_CACHE.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
            return out
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, KeyError, ValueError):
        pass
    for f in (INDEX_CACHE, SNAPSHOT):             # 过期缓存 > 仓库快照, 总比直接失败强
        try:
            return sorted((_norm(c) for c in json.loads(f.read_text(encoding="utf-8"))), key=lambda c: c["id"])
        except (OSError, json.JSONDecodeError, KeyError, ValueError, TypeError):
            continue
    raise ScaffoldError("拿不到 LeetGPU 题目清单(离线, 也没有缓存)")


def resolve(query: str) -> dict:
    """题号 / 题名 / slug -> 清单里的那一行。题名先精确匹配, 再找唯一的子串匹配。"""
    q = str(query).strip().lstrip("#")
    if not q:
        raise ScaffoldError("空的题号 / 题名")
    idx = load_index()
    if q.isdigit():
        hit = next((c for c in idx if c["id"] == int(q)), None)
        if not hit:
            raise ScaffoldError(f"LeetGPU 没有 #{q}(清单最大到 #{idx[-1]['id'] if idx else '?'})")
        return hit
    key = slug_of(q)
    exact = [c for c in idx if slug_of(c["title"]) == key]
    if exact:
        return exact[0]
    part = [c for c in idx if key in slug_of(c["title"])]
    if len(part) == 1:
        return part[0]
    if not part:
        raise ScaffoldError(f"找不到「{q}」")
    names = " / ".join(f"#{c['id']} {c['title']}" for c in part[:5])
    raise ScaffoldError(f"「{q}」对上了 {len(part)} 道: {names}{' …' if len(part) > 5 else ''}")


def fetch_detail(pid: int) -> dict | None:
    """单题详情: spec(题面 HTML) + starterCode。拿不到返回 None, 不抛 —— 文件夹照建。"""
    try:
        d = _get(f"{API}/{pid}")
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
        return None
    return d if isinstance(d, dict) and d.get("id") == pid else None


# ------------------------------------------------------------------ 建题 ----
def find_folder(pid: int) -> Path | None:
    if not PROBLEMS.exists():
        return None
    for p in PROBLEMS.iterdir():
        m = FOLDER_RE.match(p.name)
        if p.is_dir() and m and int(m.group(1)) == pid:
            return p
    return None


def starters_of(detail: dict | None) -> dict:
    out = {}
    for s in (detail or {}).get("starterCode") or []:
        lang = s.get("language")
        if lang in STARTER_LANGS and s.get("fileContent"):
            out[lang] = s["fileContent"]
    return out


def create_problem(query: str) -> dict:
    """建一道题的文件夹。已经有了就原样返回(created: False), 不覆盖任何文件。"""
    c = resolve(query)
    pid, title = c["id"], c["title"]
    old = find_folder(pid)
    if old:
        return {"ok": True, "created": False, "id": pid, "title": title, "folder": old.name}
    detail = fetch_detail(pid)
    folder = PROBLEMS / f"{pid}. {BAD_TITLE_CHARS.sub('', title).strip()}"
    folder.mkdir(parents=True)
    starters = starters_of(detail)
    if detail and detail.get("spec"):
        (folder / "problem.html").write_text(detail["spec"], encoding="utf-8")
    if starters:
        (folder / "starters.json").write_text(json.dumps(starters, ensure_ascii=False, indent=2) + "\n",
                                              encoding="utf-8")
    sol = starters.get("pytorch") or "import torch\n\n\ndef solve():\n    pass\n"
    (folder / "sol.py").write_text(sol.rstrip("\n") + "\n" + SELFTEST, encoding="utf-8")
    (folder / "note.md").write_text(f"# {title}\n", encoding="utf-8")
    meta = {"difficulty": c["difficulty"], "status": "todo", "patterns": [], "techniques": []}
    (folder / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {"ok": True, "created": True, "id": pid, "title": title, "folder": folder.name,
            "description": bool(detail and detail.get("spec"))}


def refetch_missing() -> list[str]:
    """已有文件夹里缺题面 / starter 的, 去 LeetGPU 补抓。只补缺的, 不动已有文件。"""
    done = []
    for folder in sorted(PROBLEMS.iterdir()) if PROBLEMS.exists() else []:
        m = FOLDER_RE.match(folder.name)
        html, st = folder / "problem.html", folder / "starters.json"
        if not (folder.is_dir() and m) or (html.exists() and st.exists()):
            continue
        detail = fetch_detail(int(m.group(1)))
        if not detail:
            print(f"✗ {folder.name}: 抓不到(断网? 题号下线?)", file=sys.stderr)
            continue
        got = []
        if not html.exists() and detail.get("spec"):
            html.write_text(detail["spec"], encoding="utf-8")
            got.append(html.name)
        starters = starters_of(detail)
        if not st.exists() and starters:
            st.write_text(json.dumps(starters, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            got.append(st.name)
        print(f"✓ {folder.name}: {' · '.join(got) or '(LeetGPU 上也没有)'}")
        done.append(folder.name)
    return done


if __name__ == "__main__":
    if sys.argv[1:] == ["--refetch"]:
        print(f"补了 {len(refetch_missing())} 题")
        sys.exit(0)
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    try:
        print(json.dumps(create_problem(" ".join(sys.argv[1:])), ensure_ascii=False))
    except ScaffoldError as e:
        print(f"✗ {e}", file=sys.stderr)
        sys.exit(1)
