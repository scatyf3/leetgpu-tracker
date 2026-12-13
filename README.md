# LeetGPU tracker

LeetGPU 刷题看板：每题一个文件夹，熟练度 L0–L4 + FSRS 复习 + 每日打卡热力图，本机能用 CPU 跑 torch 解法自测。
从我的 [LeetCode tracker](https://github.com/scatyf3/leetcode) 改过来的，先只搬了核心功能。题解长文在 [ai-infra-inferview](https://github.com/scatyf3/ai-infra-inferview) 的 `docs/leetgpu/`。

```bash
git clone https://github.com/scatyf3/leetgpu-tracker && cd leetgpu-tracker
python3 dashboard/scaffold.py --refetch   # 题面和 starter 不进仓库, 从 LeetGPU 抓回来
npm install && npm run build              # 前端产物 -> dashboard/web/dist/
python3 dashboard/server.py               # http://localhost:8766
```

后端只用 Python 标准库(≥ 3.9)；▶ 运行另需一个装了 torch 的解释器。

**Windows 双击启动**：`npm run build:exe`（要 `pip install pyinstaller`）在仓库根目录生成 `LeetGPU.exe`，双击 = 起 server + 开浏览器，关黑窗口 = 停。exe 只是壳，`dashboard/*.py` 运行时从仓库读，改后端不用重打包；exe 要放在仓库里（或设 `LGPU_ROOT`）。已经在跑时再双击只会开浏览器。`npm run shortcut` 建桌面 + 开始菜单快捷方式（`npm run shortcut -- -Remove` 删掉；仓库挪位置后重跑）。图标是 `dashboard/leetgpu.ico`，由 `python dashboard/make_icon.py` 照 favicon 画出来。

开发前端时另开 `npm run dev`（Vite 5174，`/api` 代理给 8766）。`npm test` 跑 vitest，`npm run typecheck` 跑 vue-tsc。

| 环境变量 | 默认 | 作用 |
|---|---|---|
| `LGPU_PORT` | 8766 | server 端口 |
| `LGPU_PYTHON` | 自动找 | ▶ 运行用的解释器。依次试：这个变量 → 起 server 的 python → PATH 上的 python3 → conda 常见位置，取第一个 `import torch` 成功的 |

## 目录

```
problems/<id>. <Title>/
  problem.html     LeetGPU 题面(HTML, 数学是 \( \) / \[ \], 前端用 KaTeX 渲染)  ┐ 不进 git,
  starters.json    官方 starter: pytorch / triton / cuda                     ┘ --refetch 抓
  sol*.py, *.cu    解法, 一题可以多份
  note.md          笔记
  meta.json        {difficulty, status, patterns, techniques, familiarity, pit, quiz, paused, doc, fsrs}
dashboard/
  server.py        纯标准库 HTTP + sqlite 索引(data.db, 从 meta.json 重建, 不进 git)
  scaffold.py      新建题目文件夹 / --refetch 补抓: 调 api.leetgpu.com
  run_sol.py       ▶ 运行的外壳: 注入 DEVICE / check(), 没 GPU 时 .cuda() 原样返回
  import_docs.py   把 docs/leetgpu/*.md 里写过的题解导进来
  fsrs.py          FSRS-6 调度(和 8765 那份同一个)
  *.jsonl          追加写的日志: attempts(打卡) / edits(改动) / reviews(复习), 进 git
  web/             Vite + Vue 前端
    src/data/roadmap.ts       学习路线: 阶段 → 组 → 题(要求的实现等级 / 选做)。改它首页就变
    src/data/challenges.json  LeetGPU 题目清单快照; 线上清单拿得到时以线上为准
```

路线里没有的题按难度折在最底下「路线外」。`roadmap.ts` 是 ai-infra-inferview 里 `src/data/leetgpu-roadmap.ts` 的副本，两边各自维护。

## 实现等级

从题目文件夹里**写过的**解法文件自动认，不用手标：

- `*.cu` → cuda；用到 triton（`import triton`、`triton.xxx`、`tl.xxx`）→ triton；其余 `.py` → torch
- 「写过」= `solve` 的函数体不只是 `pass`，或者文件里还有别的顶层函数。只有 starter 的不算

路线里给每题标了要求的等级（比如 `triton`）。首页芯片上灰框 = 要求了还没写，绿 = 写了。torch 要求被任何实现满足，triton 要求被 triton 或 cuda 满足。组标题上的「实现 m/n」数的就是这个。

## ▶ 运行

存盘后用 `LGPU_PYTHON` 跑这个文件的 `__main__`。文件末尾写自测：

```python
if __name__ == "__main__":
    x = torch.randn(1000, device=DEVICE)
    out = torch.empty_like(x)
    solve(x, out, x.numel())
    check(out, ref_fn(x))          # 打 ✓/✗ 和最大误差; 有一个 ✗ 退出码就是 1
```

这台机器没有 CUDA，所以只有 torch 解法能跑；triton 解法要 CUDA 才放行，`.cu` 一律不跑。真要测性能去 LeetGPU 上提交（详情页标题旁的「LeetGPU ↗」）。

## 熟练度和打卡

- 熟练度：L0 讲得清 → L1 熟 → L1.5 写得对但不够快 → L2 → L2.5 → L3 → L3.5 → L4 思路都不知道；另有 idea only。L0–L2.5 算「熟」
- 「＋ 做了一遍」是唯一的打卡入口，一天一题记一次。是 new / redo / warm 由 server 按日志判断。打卡不改熟练度
- 首页芯片左边的圆点点一下 = 往熟的方向走一档

## 从文档站导题解

```bash
python3 dashboard/import_docs.py                         # 预览
python3 dashboard/import_docs.py --write                 # 写盘
python3 dashboard/import_docs.py --docs <路径> --write   # 文档站不在 ../ai-infra-inferview 时
```

文档站页面 frontmatter 里有 `leetgpu: [题号]` 的页面会被导入：

- 每个含 `def solve(` 的代码块各存成一份解法
- 缺的 kernel 定义从同页别的块搬过来，缺的 import 补上
- 页面正文写进 note.md
- 页面第一次进 git 的日期记成建档日和首次打卡日

只覆盖 starter 原样、或者和上次导出一字不差的文件，所以可以反复跑。

## 还没搬的（8765 有）

手机同步、只读线上站、语法卡组、Mock、里程碑配速、导出对话。
