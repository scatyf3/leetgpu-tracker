#!/usr/bin/env python3
"""
LeetGPU 看板 —— 照着 leetcode/tracker 的看板做的, 题目换成 LeetGPU。

后端纯标准库(http.server + sqlite3), 零 pip 安装。前端是 dashboard/web/ 下的 Vite 工程,
这里只伺候它的构建产物 dashboard/web/dist/ (先在 leetgpu-tracker/ 下 npm install && npm run build)。

真相源 : problems/<编号>. <标题>/meta.json (git 追踪)
索引层 : data.db  (SQLite, 由 sync() 从 meta.json 重建, gitignore)
解法   : 题目文件夹里的 *.py / *.cu, 实现等级(torch / triton / cuda)由文件内容认出来, 不另存
日志   : reviews.jsonl(复习评分) / edits.jsonl(改标签) / attempts.jsonl(做题打卡), 只追加, git 追踪

掌握度不另存: S1/S2/S3 全部由 meta.json 的 familiarity (L0..L4, 含半档) 算出来, 规则在前端 lib/fam.ts。
分组不另存: 首页的分组直接读仓库的 src/data/leetgpu-roadmap.ts(前端构建时 import), 和文档站同一份。

run:
    python dashboard/server.py
then open http://localhost:8766
"""
from __future__ import annotations

import ast
import json
import mimetypes
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
from datetime import date, timedelta
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlparse, unquote, parse_qs

import fsrs              # FSRS-6 调度算法(见 dashboard/fsrs.py, 原样搬自 leetcode/tracker)
import scaffold          # 题号/题名 -> 建题目文件夹(见 dashboard/scaffold.py)

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent                     # leetgpu-tracker/
PROBLEMS = scaffold.PROBLEMS           # 题目文件夹都在 problems/ 下
DB = HERE / "data.db"
PORT = int(os.environ.get("LGPU_PORT", 8766))     # 8765 留给 LeetCode 看板
REVIEW_LOG = HERE / "reviews.jsonl"   # 每次评分追加一行, 留给以后跑 FSRS 优化器
EDIT_LOG = HERE / "edits.jsonl"       # 每次改熟练度/状态/标签追加一行(只记 diff), 时间轴靠它倒推
ATTEMPT_LOG = HERE / "attempts.jsonl"  # 每次「做了一遍」打卡追加一行, 每日 / 本周靠它
SESSION_FILE = HERE / "session.json"  # 当前这轮复习的队列快照, **易失状态**, 不进 git
_REVIEW_LOCK = threading.Lock()       # ThreadingHTTPServer + meta.json 读改写 + 日志追加, 必须串行
WEB_DIST = HERE / "web" / "dist"
STATIC_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json",
    ".svg": "image/svg+xml",
    ".woff2": "font/woff2",
    ".woff": "font/woff",
    ".ttf": "font/ttf",
}
NO_BUILD_PAGE = """<!doctype html><meta charset="utf-8"><title>LeetGPU 看板 · 还没构建</title>
<body style="font:15px/1.7 system-ui,sans-serif;max-width:620px;margin:12vh auto;padding:0 20px">
<h2>前端还没构建</h2>
<p>API 已经起来了, 但 <code>dashboard/web/dist/</code> 不存在。在 leetgpu-tracker/ 目录下跑一次:</p>
<pre style="background:#f6f6f7;padding:12px 14px;border-radius:8px">npm install
npm run build</pre>
<p>然后刷新这页。改前端时用 <code>npm run dev</code>(热更新, http://localhost:5174, /api 自动代理到这里)。</p>
</body>"""

FOLDER_RE = scaffold.FOLDER_RE
NOTE_FILE = "note.md"
ANSWER_FILE = "answer.md"   # 复习用的答案卡: 一句话思路, 和 note.md 的流水账分开
STARTERS_FILE = "starters.json"
LIST_FIELDS = ("patterns", "techniques")


# ---------------------------------------------------------------- scan / db ---
def scan_folders():
    """Yield (id, title, folder) for every '<num>. <title>' folder under problems/."""
    if not PROBLEMS.exists():
        return
    for p in sorted(PROBLEMS.iterdir()):
        if not p.is_dir():
            continue
        m = FOLDER_RE.match(p.name)
        if m:
            yield int(m.group(1)), m.group(2).strip(), p.name


def read_meta(folder: str) -> dict:
    f = PROBLEMS / folder / "meta.json"
    if f.exists():
        try:
            return json.loads(f.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            pass
    return {}


def write_meta(folder: str, meta: dict):
    """原子写: 复习时一天要跑几十次, 中途被打断不能留下半个 meta.json。"""
    f = PROBLEMS / folder / "meta.json"
    tmp = f.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, f)


def fam_level(meta: dict):
    """熟练度 0..4 (0 = 最熟), 缺键 = 还没评 -> None。
    别写成 int(x or 0): 0 是阶梯**顶端**, 那会把没评过的题静默算成最熟; int(1.5) 也会吞掉半档。"""
    v = meta.get("familiarity")
    if v is None or v == "":
        return None
    try:
        return fam_num(v)
    except (TypeError, ValueError):
        return None


def fam_num(v):
    """整数档回 int, 半档回 float —— 写回 meta.json 时 1 还是 1 而不是 1.0。"""
    f = float(v)
    return int(f) if f.is_integer() else f


# ------------------------------------------------------- 解法文件: 实现等级 ---
# 实现等级不手填: 题目文件夹里有哪种**写过的**解法, 就算做到了哪一级。
#   *.cu                 -> cuda
#   *.py 里 import triton -> triton
#   其余 *.py             -> torch
# 「写过」= 不再是 starter 那个空壳(solve 的函数体不只是 pass / 注释)。只看 solve 是不够的:
# triton 解法的活都在 @triton.jit 的 kernel 里, 所以文件里只要多出别的顶层函数也算写过。
SOL_EXTS = (".py", ".cu")


def sol_lang(name: str, content: str) -> str:
    if name.endswith(".cu"):
        return "cuda"
    # 文档里的片段常常不写 import, 所以光看用法也算: triton.cdiv / @triton.jit / tl.xxx
    if re.search(r"^\s*(import\s+triton|from\s+triton\b)", content, re.M) \
            or re.search(r"(?<![\w.])(triton|tl)\.\w", content):
        return "triton"
    return "torch"


def sol_written(name: str, content: str) -> bool:
    if name.endswith(".cu"):
        body = re.search(r"\bsolve\s*\([^)]*\)\s*\{(.*)\}", content, re.S)
        return not body or bool(re.sub(r"//.*|/\*.*?\*/|\s", "", body.group(1), flags=re.S))
    try:
        tree = ast.parse(content)
    except SyntaxError:
        return True                                   # 写了一半语法还不对 —— 那也是写过了
    funcs = [n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
    solve = next((f for f in funcs if f.name == "solve"), None)
    if solve is None:
        return False
    if any(f is not solve for f in funcs):
        return True
    trivial = all(isinstance(s, ast.Pass) or (isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant))
                  for s in solve.body)
    return not trivial


def solution_files(folder: Path) -> list[Path]:
    return sorted(f for f in folder.iterdir() if f.is_file() and f.suffix in SOL_EXTS)


def impls_of(folder: Path) -> list[str]:
    out = set()
    for f in solution_files(folder):
        c = f.read_text(encoding="utf-8", errors="replace")
        if sol_written(f.name, c):
            out.add(sol_lang(f.name, c))
    return [k for k in ("torch", "triton", "cuda") if k in out]


def db():
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    return con


# 列名在这里、在 COLUMNS 里各写一次, INSERT 用显式列名 —— 位置式 INSERT 加一列漏改一处,
# familiarity 就会悄悄挪进 status。
SCHEMA = """CREATE TABLE problems(
    id INTEGER PRIMARY KEY,
    title TEXT, folder TEXT,
    patterns TEXT, techniques TEXT,
    difficulty TEXT, status TEXT,
    familiarity REAL,                    -- REAL: 阶梯有半档(L1.5)
    due TEXT, stability REAL, reps INTEGER, last_review TEXT, fsrs_state TEXT,
    paused TEXT,                         -- 暂停复习的起始日期, "" = 没暂停
    impls TEXT,                          -- 写过的实现等级 ["torch", "triton"], 由解法文件认出来
    fsrs TEXT                            -- 完整的 fsrs 卡(JSON)
)"""

COLUMNS = ("id", "title", "folder", "patterns", "techniques", "difficulty", "status", "familiarity",
           "due", "stability", "reps", "last_review", "fsrs_state", "paused", "impls", "fsrs")


def init_db():
    """(Re)create the index table. Dropping first means schema changes need no migration."""
    with db() as con:
        con.execute("DROP TABLE IF EXISTS problems")
        con.execute(SCHEMA)


def sync():
    """Rebuild the SQLite index from folders + their meta.json."""
    init_db()
    rows = []
    for pid, title, folder in scan_folders():
        m = read_meta(folder)
        f = m.get("fsrs") or {}              # 没有这个 key = 还不是复习卡片
        rows.append((
            pid, title, folder,
            json.dumps(m.get("patterns", []), ensure_ascii=False),
            json.dumps(m.get("techniques", []), ensure_ascii=False),
            m.get("difficulty", ""),
            m.get("status", "solved"),
            fam_level(m),
            f.get("due", ""),                    # "" = 不是卡片, 前端靠这个判断
            float(f.get("stability") or 0),
            int(f.get("reps") or 0),
            f.get("last_review", ""),
            f.get("state", ""),
            m.get("paused") or "",
            json.dumps(impls_of(PROBLEMS / folder)),
            json.dumps(f, ensure_ascii=False),
        ))
    cols, marks = ",".join(COLUMNS), ",".join("?" * len(COLUMNS))
    with db() as con:
        con.executemany(f"INSERT INTO problems ({cols}) VALUES ({marks})", rows)
    return len(rows)


def _unpack(row):
    d = dict(row)
    for k in LIST_FIELDS + ("impls",):
        d[k] = json.loads(d[k] or "[]")
    d["fsrs"] = json.loads(d.get("fsrs") or "{}")
    if d.get("familiarity") is not None:
        d["familiarity"] = fam_num(d["familiarity"])   # REAL 列读回来是 2.0, 收敛回 2
    return d


def list_problems():
    with db() as con:
        return [_unpack(r) for r in con.execute("SELECT * FROM problems ORDER BY id")]


def folder_of(pid: int) -> str | None:
    with db() as con:
        r = con.execute("SELECT folder FROM problems WHERE id=?", (pid,)).fetchone()
    return r["folder"] if r else None


def _read(f: Path) -> str:
    return f.read_text(encoding="utf-8", errors="replace") if f.exists() else ""


def get_detail(pid: int):
    with db() as con:
        r = con.execute("SELECT * FROM problems WHERE id=?", (pid,)).fetchone()
    if not r:
        return None
    d = _unpack(r)
    folder = PROBLEMS / d["folder"]
    d["solutions"] = []
    for f in solution_files(folder):
        c = _read(f)
        d["solutions"].append({"name": f.name, "content": c, "lang": sol_lang(f.name, c),
                               "written": sol_written(f.name, c)})
    d["description"] = _read(folder / "problem.html")      # LeetGPU spec, 没抓到就是空串
    try:
        d["starters"] = json.loads(_read(folder / STARTERS_FILE) or "{}")
    except json.JSONDecodeError:
        d["starters"] = {}
    d["note_file"] = NOTE_FILE
    d["note"] = _read(folder / NOTE_FILE)
    m = read_meta(d["folder"])
    d["answer"] = _read(folder / ANSWER_FILE)
    d["quiz"] = m.get("quiz") or {}
    d["pit"] = m.get("pit") or ""
    d["doc"] = m.get("doc") or ""                          # 文档站上的题解页(docs/leetgpu/*.md), 有就链过去
    d["url"] = scaffold.url_of(d["title"])
    card = m.get("fsrs") or fsrs.new_card()
    d["fsrs"] = card
    d["fsrs_preview"] = fsrs.preview(card, today_str())
    # 现在打卡会记进哪一半。**判据只写在服务端一处**(attempt_state), 前端照抄这个字段 ——
    # 按钮上的预告和真正落盘的那一笔必须是同一个答案。
    d["attempt_next"] = attempt_state(d["id"], d.get("familiarity"))
    return d


def save_note(pid: int, content: str) -> bool:
    folder = folder_of(pid)
    if not folder:
        return False
    (PROBLEMS / folder / NOTE_FILE).write_text(content, encoding="utf-8")
    return True


def save_answer(pid: int, content: str) -> bool:
    """写复习答案卡(answer.md)。空内容 = 删掉这个文件, 别留个空壳。"""
    folder = folder_of(pid)
    if not folder:
        return False
    f = PROBLEMS / folder / ANSWER_FILE
    if content.strip():
        f.write_text(content, encoding="utf-8")
    elif f.exists():
        f.unlink()
    return True


SOL_NAME_RE = re.compile(r"^[\w一-鿿\-. ]+\.(py|cu)$")


def sol_path(folder: Path, name: str) -> Path | None:
    """解析一个解法文件名。带路径成分的、不是 .py / .cu 的一律拒绝(不悄悄改名)。"""
    if name != Path(name).name or not SOL_NAME_RE.match(name):
        return None
    # 叫 triton.py / torch.py 的文件会在 import 时盖掉真正的包, 跑起来是一串莫名其妙的 AttributeError
    if name in ("triton.py", "torch.py"):
        return None
    return folder / name


def save_solution(pid: int, name: str, content: str) -> bool:
    folder = folder_of(pid)
    if not folder:
        return False
    f = sol_path(PROBLEMS / folder, name)
    if f is None:
        return False
    f.write_text(content, encoding="utf-8")
    sync()                       # 实现等级是从解法文件认出来的, 写了一个就可能多一级
    return True


# ------------------------------------------------------------ ▶ 运行 ------
RUN_TIMEOUT = 60          # 秒; import torch 本身就要两三秒, 给宽一点
RUN_OUT_CAP = 200_000     # 字符; 循环里 print 刷屏时截断
_PY = {"checked": False, "exe": None, "cuda": False, "torch": ""}


def torch_python() -> dict:
    """找一个装了 torch 的解释器跑解法。看板自己只要标准库, 可以跑在任何 python 上,
    解法却要 torch —— 两者常常不是同一个。顺序: LGPU_PYTHON 环境变量 > 跑 server 的这个
    > PATH 上的 python3 / python > 几个常见的 conda 位置。查一次缓存到进程结束。"""
    with _PY_LOCK:                     # 启动时的后台线程和第一次 ▶ 运行 可能同时进来
        if not _PY["checked"]:
            _find_torch_python()
    return _PY


_PY_LOCK = threading.Lock()


def _find_torch_python():
    home = Path.home()
    # 打包成 exe 时 sys.executable 是 LeetGPU.exe 自己, 拿它跑 `-c import torch` 会再起一个看板
    own = None if getattr(sys, "frozen", False) else sys.executable
    cands = [os.environ.get("LGPU_PYTHON"), own, shutil.which("python3"), shutil.which("python"),
             "/opt/anaconda3/bin/python", "/opt/miniconda3/bin/python",
             str(home / "anaconda3/bin/python"), str(home / "miniconda3/bin/python"),
             str(home / "miniforge3/bin/python"),
             *(str(home / d / "python.exe") for d in ("anaconda3", "miniconda3", "miniforge3"))]
    seen = set()
    for exe in cands:
        if not exe or exe in seen or not Path(exe).exists():
            continue
        seen.add(exe)
        try:
            p = subprocess.run([exe, "-c", "import torch;print(torch.__version__, torch.cuda.is_available())"],
                               capture_output=True, text=True, timeout=60)
        except (OSError, subprocess.TimeoutExpired):
            continue
        if p.returncode == 0 and p.stdout.strip():
            ver, cuda = p.stdout.split()[:2]
            _PY.update(exe=exe, cuda=cuda == "True", torch=ver)
            break
    _PY["checked"] = True


def run_solution(pid: int, name: str) -> dict | None:
    """在题目文件夹里跑一个 .py(经 run_sol.py 塞 DEVICE / check), 返回输出。
    跑的是磁盘上的文件 —— 前端在跑之前先存盘。"""
    folder = folder_of(pid)
    if not folder:
        return None
    f = sol_path(PROBLEMS / folder, name)
    if f is None or not f.is_file():
        return {"ok": False, "error": "没有这个解法文件"}
    lang = sol_lang(f.name, _read(f))
    py = torch_python()
    if lang == "cuda":
        return {"ok": False, "error": "CUDA 解法本地不编译 —— 提交到 LeetGPU 上测"}
    if not py["exe"]:
        return {"ok": False, "error": "没找到装了 torch 的 Python —— 设环境变量 LGPU_PYTHON=/path/to/python 再重启 server"}
    if lang == "triton" and not py["cuda"]:
        return {"ok": False, "error": "Triton 解法要 NVIDIA GPU, 本机跑不了 —— 提交到 LeetGPU 上测"}
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1"}
    t0 = time.perf_counter()
    try:
        p = subprocess.run([py["exe"], str(HERE / "run_sol.py"), f.name],
                           cwd=PROBLEMS / folder, env=env, stdin=subprocess.DEVNULL, capture_output=True,
                           timeout=RUN_TIMEOUT)
        code, out, err, timed_out = p.returncode, p.stdout, p.stderr, False
    except subprocess.TimeoutExpired as e:
        code, out, err, timed_out = None, e.stdout or b"", e.stderr or b"", True
    ms = round((time.perf_counter() - t0) * 1000)

    def dec(b: bytes) -> str:
        s = b.decode("utf-8", errors="replace")
        return s if len(s) <= RUN_OUT_CAP else s[:RUN_OUT_CAP] + "\n… (输出太长, 截断了)"

    return {"ok": True, "code": code, "timeout": timed_out, "ms": ms, "stdout": dec(out), "stderr": dec(err),
            "device": "cuda" if py["cuda"] else "cpu", "torch": py["torch"]}


# --------------------------------------------------------------- 日志 ------
UNDONE = ("todo", "idea")   # 还没做过: 不进复习队列, 打卡后自动翻成 solved
LOGGED_FIELDS = ("patterns", "techniques", "difficulty", "status", "familiarity", "paused")


def today_str() -> str:
    """本地日期。前端用 toLocaleDateString('sv') 得到同样的格式, 两边都是本地时区。"""
    return time.strftime("%Y-%m-%d")


def read_jsonl(path: Path) -> list:
    """把一个只追加的日志整个读出来。坏行直接跳过 —— 一行读不动不该让整页图表打不开。"""
    if not path.exists():
        return []
    out = []
    try:
        with path.open(encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    e = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(e, dict) and e.get("date"):
                    out.append(e)
    except OSError:
        return []
    return out


def write_jsonl(path: Path, rows: list):
    tmp = path.with_suffix(".jsonl.tmp")
    tmp.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    os.replace(tmp, path)


def append_jsonl(path: Path, rows: list):
    if not rows:
        return
    with path.open("a", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def append_edit_log(pid: int, before: dict, after: dict):
    """把这次保存**真正改动**的字段追加成日志行, 一个字段一行。前端每次都发全量字段, 不 diff 就全是噪音。"""
    ts, day = int(time.time()), today_str()
    rows = []
    for k in LOGGED_FIELDS:
        old, cur = before.get(k), after.get(k)
        if old == cur:
            continue
        if k in LIST_FIELDS:
            o, c = list(old or []), list(cur or [])
            rows.append({"ts": ts, "date": day, "id": pid, "field": k,
                         "added": [x for x in c if x not in o], "removed": [x for x in o if x not in c]})
        else:
            rows.append({"ts": ts, "date": day, "id": pid, "field": k, "from": old, "to": cur})
    append_jsonl(EDIT_LOG, rows)


def log_problem_created(pid: int):
    """新建题目文件夹也记一行 —— 时间轴上「未做 → 进了库」那一步全靠它。"""
    append_jsonl(EDIT_LOG, [{"ts": int(time.time()), "date": today_str(), "id": pid,
                             "field": "exists", "from": None, "to": True}])


# ---------------------------------------------------- 做题打卡 (attempts) ---
# 单开一份日志的理由: edits.jsonl 只记升降档, 于是「重做一遍 L4 但没升上去」全库没有痕迹。
# 日课要是从它算, 唯一的得分方式就是让 familiarity 变好看。这份日志记的是**动作**, 效果一概不参与。

def folder_born(pid: int):
    """这道题的文件夹是哪天建的 —— edits.jsonl 里第一条 exists: null -> true 的日期。"""
    for e in read_jsonl(EDIT_LOG):
        if e.get("id") == pid and e.get("field") == "exists" and e.get("to"):
            return e.get("date")
    return None


def attempt_state(pid: int, fam) -> dict:
    """这一笔算哪一类。**先问"以前碰过没有", 再看档位** —— 顺序不能反:
    只看档位的话「今天新建 → 做一遍 → 不会 → 评 L4 → 打卡」会被算成复习重做。
      new  = 之前没打过卡, 且(从没评过档 或 文件夹是今天才建的)
      redo = 碰过 + 打卡时 L3 / L3.5 / L4
      warm = 其余(打卡时 L0–L2.5), 记一行但只算巩固
    """
    today = today_str()
    seen = any(a.get("id") == pid and a.get("date", "") < today for a in read_jsonl(ATTEMPT_LOG))
    born = folder_born(pid)
    first = (not seen) and (fam is None or born == today)
    kind = "new" if first else ("redo" if fam is not None and fam >= 3 else "warm")
    return {"kind": kind, "first": first, "born": born, "seen": seen, "fam": fam}


def log_attempt(pid: int, undo: bool = False) -> dict:
    """打一次卡, 或撤销今天这道题的那次。一天一题最多一条; 撤销只能删当天当题那一条。"""
    folder = folder_of(pid)
    if not folder:
        return {"ok": False, "error": "没这道题"}
    today = today_str()
    promoted = False
    with _REVIEW_LOCK:
        rows = read_jsonl(ATTEMPT_LOG)
        mine = [a for a in rows if a.get("id") == pid and a.get("date") == today]
        if undo:
            if mine:
                write_jsonl(ATTEMPT_LOG, [a for a in rows if a not in mine])
            return {"ok": True, "logged": False, "kind": None}
        if mine:
            return {"ok": True, "logged": True, "dup": True, "kind": mine[0].get("kind"), "fam": mine[0].get("fam")}
        meta = read_meta(folder)
        fam = fam_level(meta)
        st = attempt_state(pid, fam)
        row = {"ts": int(time.time()), "date": today, "id": pid,
               "kind": st["kind"], "fam": fam, "born": st["born"], "seen": st["seen"]}
        append_jsonl(ATTEMPT_LOG, [row])
        # 做过一遍就不再是 todo / idea —— 不翻的话永远进不了复习队列。undo 不翻回去
        if meta.get("status") in UNDONE:
            before = {k: meta.get(k) for k in LOGGED_FIELDS}
            meta["status"] = "solved"
            write_meta(folder, meta)
            append_edit_log(pid, before, meta)
            promoted = True
    if promoted:
        sync()
    return {"ok": True, "logged": True, "kind": row["kind"], "fam": fam}


def set_paused(meta: dict, on: bool, today: str):
    """暂停 / 恢复复习。meta["paused"] 存的是**开始暂停的那天**。
    恢复时把 fsrs 的 due 和 last_review 一起往后推停掉的天数 —— 只推 due 的话, 下次评分的
    elapsed_days 会把暂停那段算进去, stability 被高估。重复暂停 / 恢复都是空操作。"""
    since = meta.get("paused")
    if on:
        if not since:
            meta["paused"] = today
        return
    if not since:
        return
    meta.pop("paused", None)
    try:
        days = (date.fromisoformat(today) - date.fromisoformat(since)).days
    except ValueError:
        return
    card = meta.get("fsrs")
    if days <= 0 or not card:
        return
    for k in ("due", "last_review"):
        if card.get(k):
            card[k] = (date.fromisoformat(card[k]) + timedelta(days=days)).isoformat()


def save_meta(pid: int, payload: dict) -> bool:
    folder = folder_of(pid)
    if not folder:
        return False
    with _REVIEW_LOCK:
        meta = read_meta(folder)
        before = {k: meta.get(k) for k in LOGGED_FIELDS}
        for k in LIST_FIELDS + ("difficulty", "status", "quiz"):
            if k in payload:
                meta[k] = payload[k]
        if "pit" in payload:                 # 坑 = 这题真栽过的实现细节, 复习揭晓时翻出来
            v = str(payload["pit"] or "").strip()
            if v:
                meta["pit"] = v
            else:
                meta.pop("pit", None)
        if "paused" in payload:
            set_paused(meta, bool(payload["paused"]), today_str())
        if "familiarity" in payload:         # 0 是 L0 不是"未评" —— 未评就是没有这个键
            v = payload["familiarity"]
            if v is None or v == "":
                meta.pop("familiarity", None)
            else:
                meta["familiarity"] = fam_num(v)
        write_meta(folder, meta)
        append_edit_log(pid, before, meta)
        sync()
    return True


# ------------------------------------------------------------------ 复习 ------
def _label(pid, titles: dict) -> dict:
    return {"id": pid, "title": titles.get(pid) or "?"}


def read_session() -> dict:
    try:
        return json.loads(SESSION_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"open": False, "queue": [], "deferred": [], "note": "还没有过复习会话"}


def write_session(body: dict) -> dict:
    """把前端这一轮复习的队列快照落盘(覆盖写)。易失状态, 不是数据源;
    唯一会被读回去的是 defers(今天押过队尾的题), 见 review_carry()。"""
    with db() as con:
        titles = {r["id"]: r["title"] for r in con.execute("SELECT id, title FROM problems")}

    def one(x):
        try:
            return int(x)
        except (TypeError, ValueError):
            return None

    def ids(key, cap=500):
        return [i for i in (one(x) for x in (body.get(key) or [])[:cap]) if i is not None]

    cur = one(body.get("current"))
    snap = {
        "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
        "open": bool(body.get("open")),
        "mode": body.get("mode") if body.get("mode") in ("fsrs", "order", "random") else "?",
        "done": int(body.get("done") or 0),
        "total": int(body.get("total") or 0),
        "current": _label(cur, titles) if cur is not None else None,
        "queue": [_label(i, titles) for i in ids("queue")],
        "deferred": [_label(i, titles) for i in ids("deferred")],
        "defers": {"date": today_str(), "problems": ids("deferred")},
    }
    tmp = SESSION_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(snap, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, SESSION_FILE)
    return {"ok": True}


def review_carry() -> dict:
    """今天这一轮里, 关掉面板再打开时不该丢的两类题:
    deferred = 押过队尾的(session.json); again = 今天**最后一次**评分是 1 的(reviews.jsonl)。"""
    today = today_str()
    d = read_session().get("defers") or {}
    deferred = (d.get("problems") or []) if d.get("date") == today else []
    last = {}
    for e in read_jsonl(REVIEW_LOG):
        if e.get("date") != today:
            continue
        last.pop(e.get("id"), None)             # 先删再插, 让 dict 顺序跟着最后一次走
        last[e.get("id")] = e.get("rating")
    again = [i for i, r in last.items() if r == 1 and i is not None]
    return {"date": today, "deferred": deferred, "again": again}


def review_card(pid: int, rating: int):
    """评一次分: 更新 meta.json 的 fsrs 字段 + 追加日志 + 重建索引。整段串行。"""
    with _REVIEW_LOCK:
        folder = folder_of(pid)
        if not folder:
            return None
        today = today_str()
        meta = read_meta(folder)
        before = meta.get("fsrs") or fsrs.new_card()
        card, interval = fsrs.review(before, rating, today)
        meta["fsrs"] = card
        write_meta(folder, meta)
        last = before.get("last_review") or ""
        # ⚠️ state / stability / difficulty 记的是**评分前**的值 —— FSRS 优化器要的就是这个
        append_jsonl(REVIEW_LOG, [{
            "ts": int(time.time()), "date": today, "id": pid, "rating": rating,
            "state": before.get("state", "new"),
            "elapsed_days": (date.fromisoformat(today) - date.fromisoformat(last)).days if last else None,
            "stability": before.get("stability"), "difficulty": before.get("difficulty"),
            "new_stability": card["stability"], "new_difficulty": card["difficulty"],
            "interval": interval, "due": card["due"],
        }])
        sync()
    return {"ok": True, "id": pid, "interval": interval, "due": card["due"],
            "card": card, "preview": fsrs.preview(card, today)}


def reset_card(pid: int) -> bool:
    """退回成非卡片(删掉 meta 里的 fsrs)。日志不动 —— 那是历史。"""
    with _REVIEW_LOCK:
        folder = folder_of(pid)
        if not folder:
            return False
        meta = read_meta(folder)
        if "fsrs" in meta:
            del meta["fsrs"]
            write_meta(folder, meta)
            sync()
        return True


def challenges() -> list:
    """LeetGPU 全量题目清单(scaffold 缓存一周)。拿不到返回空 —— 首页只是少了路线外那几组。"""
    try:
        return scaffold.load_index()
    except scaffold.ScaffoldError:
        return []


# ------------------------------------------------------------------- http ----
class Handler(BaseHTTPRequestHandler):
    def _send(self, code, body, ctype="application/json"):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False)
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")     # 本地站, 一切现读磁盘
        self.end_headers()
        self.wfile.write(data)

    def _body_json(self):
        n = int(self.headers.get("Content-Length", 0))
        return json.loads(self.rfile.read(n) or b"{}")

    def _local_json_request(self) -> bool:
        """会改磁盘 / 执行代码的请求只放行本机看板页面发来的:
        - Content-Type 必须是 JSON: 别的网站跨域发 JSON 要先过预检(OPTIONS), 这里不应答, 浏览器就拦了
        - Host 必须是 localhost / 127.0.0.1: 挡 DNS rebinding
        - 带 Origin 的话也必须是本机(Vite 开发服务器也算)"""
        local = re.compile(r"^(localhost|127\.0\.0\.1)(:\d+)?$")
        if not (self.headers.get("Content-Type") or "").startswith("application/json"):
            return False
        if not local.match(self.headers.get("Host") or ""):
            return False
        origin = self.headers.get("Origin")
        if origin is not None:
            m = re.match(r"^https?://([^/]+)$", origin)
            if not m or not local.match(m.group(1)):
                return False
        return True

    def _static(self, path):
        if not (WEB_DIST / "index.html").is_file():
            return self._send(503, NO_BUILD_PAGE, "text/html; charset=utf-8")
        rel = "index.html" if path in ("/", "/index.html") else unquote(path).lstrip("/")
        f = (WEB_DIST / rel).resolve()
        if not f.is_relative_to(WEB_DIST.resolve()) or not f.is_file():
            return self._send(404, {"error": "not found"})
        ctype = STATIC_TYPES.get(f.suffix) or mimetypes.guess_type(f.name)[0] or "application/octet-stream"
        return self._send(200, f.read_bytes(), ctype)

    def do_GET(self):
        path = urlparse(self.path).path
        if not path.startswith("/api/"):
            return self._static(path)
        if path == "/api/problems":
            return self._send(200, list_problems())
        if path == "/api/challenges":
            return self._send(200, {"challenges": challenges()})
        if path == "/api/review/session":
            return self._send(200, read_session())
        if path == "/api/review/carry":
            return self._send(200, review_carry())
        if path == "/api/reviews":
            return self._send(200, {"reviews": read_jsonl(REVIEW_LOG)})
        if path == "/api/edits":
            return self._send(200, {"edits": read_jsonl(EDIT_LOG)})
        if path == "/api/attempts":
            return self._send(200, {"attempts": read_jsonl(ATTEMPT_LOG)})
        if path == "/api/runtime":
            py = torch_python()
            return self._send(200, {"python": py["exe"], "torch": py["torch"], "cuda": py["cuda"]})
        m = re.match(r"^/api/problems/(\d+)$", path)
        if m:
            d = get_detail(int(m.group(1)))
            return self._send(200, d) if d else self._send(404, {"error": "not found"})
        self._send(404, {"error": "not found"})

    def do_POST(self):
        path = urlparse(self.path).path
        if not self._local_json_request():
            return self._send(403, {"ok": False, "error": "只接受本机看板发来的 JSON 请求"})
        if path == "/api/sync":
            return self._send(200, {"synced": sync()})
        if path == "/api/attempts":
            body = self._body_json()
            try:
                pid = int(body.get("id"))
            except (TypeError, ValueError):
                return self._send(400, {"ok": False, "error": "缺 id"})
            return self._send(200, log_attempt(pid, body.get("op") == "undo"))
        if path == "/api/review/session":
            return self._send(200, write_session(self._body_json()))
        m = re.match(r"^/api/problems/(\d+)/run$", path)
        if m:
            res = run_solution(int(m.group(1)), str(self._body_json().get("name") or ""))
            return self._send(200, res) if res else self._send(404, {"ok": False, "error": "not found"})
        m = re.match(r"^/api/review/(\d+)$", path)
        if m:
            pid = int(m.group(1))
            body = self._body_json()
            if body.get("op") == "reset":
                return self._send(200, {"ok": reset_card(pid)})
            try:
                rating = int(body.get("rating", 0))
            except (TypeError, ValueError):
                rating = 0
            if rating not in (1, 2, 3, 4):
                return self._send(400, {"ok": False, "error": "rating 必须是 1..4"})
            res = review_card(pid, rating)
            return self._send(200, res) if res else self._send(404, {"ok": False, "error": "not found"})
        if path == "/api/problems":
            # 给题号或题名: 拉题面 + starter, 建 sol.py / note.md, 然后立刻进索引表
            try:
                r = scaffold.create_problem(str(self._body_json().get("query", "")))
            except scaffold.ScaffoldError as e:
                return self._send(400, {"ok": False, "error": str(e)})
            if r.get("created"):
                with _REVIEW_LOCK:
                    log_problem_created(int(r["id"]))
                sync()
            return self._send(200, r)
        self._send(404, {"error": "not found"})

    def do_PUT(self):
        path = urlparse(self.path).path
        if not self._local_json_request():
            return self._send(403, {"ok": False, "error": "只接受本机看板发来的 JSON 请求"})
        m = re.match(r"^/api/problems/(\d+)/note$", path)
        if m:
            ok = save_note(int(m.group(1)), self._body_json().get("content", ""))
            return self._send(200 if ok else 404, {"ok": ok})
        m = re.match(r"^/api/problems/(\d+)/solutions/(.+)$", path)
        if m:
            ok = save_solution(int(m.group(1)), unquote(m.group(2)), self._body_json().get("content", ""))
            return self._send(200 if ok else 400, {"ok": ok})
        m = re.match(r"^/api/problems/(\d+)/answer$", path)
        if m:
            ok = save_answer(int(m.group(1)), self._body_json().get("content", ""))
            return self._send(200 if ok else 404, {"ok": ok})
        m = re.match(r"^/api/problems/(\d+)/meta$", path)
        if m:
            ok = save_meta(int(m.group(1)), self._body_json())
            return self._send(200 if ok else 404, {"ok": ok})
        self._send(404, {"error": "not found"})

    def log_message(self, *a):  # quieter console
        pass


def main():
    PROBLEMS.mkdir(exist_ok=True)
    n = sync()
    print(f"indexed {n} problems -> {DB.name}")
    # 找装了 torch 的解释器要 import torch 好几秒, 放后台, 不拖慢启动
    threading.Thread(target=torch_python, daemon=True).start()
    print(f"serving  http://localhost:{PORT}   (Ctrl+C to stop)")
    if not (WEB_DIST / "index.html").is_file():
        print("⚠ 前端还没构建 —— 在 leetgpu-tracker/ 下跑 `npm install && npm run build`, 或者 `npm run dev` 走热更新")
    try:
        ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
    except KeyboardInterrupt:
        print("\nbye")
        sys.exit(0)


if __name__ == "__main__":
    main()
