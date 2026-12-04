"""看板「▶ 运行」用的启动器: <装了 torch 的 python> run_sol.py <题目文件夹里的 .py>

LeetGPU 的题都是 `def solve(..., output, ...)`, 结果写进传进来的 output。题面上说 tensor 在 GPU 上,
但 PyTorch 解法的逻辑和设备无关 —— 这里把两样东西塞进 builtins, 自测就能在没 GPU 的机器上跑:

    DEVICE  有 CUDA 就是 "cuda", 否则 "cpu"。自测里造输入用它: torch.tensor([...], device=DEVICE)
    check(out, ref, atol=1e-4, rtol=1e-4)
            对一个答案, 打印 ✓ / ✗ 和最大误差。任何一次 ✗ 都会让进程退出码变 1,
            看板上那一栏就标红 —— 不用自己写 assert。

没 CUDA 时顺手把 Tensor.cuda() 换成原样返回, 解法里写了 .cuda() 的也能跑。
文件末尾的 `if __name__ == "__main__":` 照常执行(runpy 按 __main__ 跑)。
"""
import atexit
import builtins
import os
import runpy
import sys

import torch

DEVICE = "cuda" if torch.cuda.is_available() else "cpu"
_FAILED = []


def check(out, ref, atol=1e-4, rtol=1e-4, name=None):
    """比较 out 和 ref(tensor / list / 数字都行), 打印一行结果, 返回 bool。"""
    label = name or f"check #{len(_CHECKED) + 1}"
    _CHECKED.append(label)
    o = torch.as_tensor(out).detach().to("cpu", torch.float64)
    r = torch.as_tensor(ref).detach().to("cpu", torch.float64)
    if o.shape != r.shape and o.numel() == r.numel():
        o = o.reshape(r.shape)          # output 常是摊平的一维, ref 照题面写成二维 —— 元素对得上就算
    if o.shape != r.shape:
        print(f"✗ {label}: 形状不对 {tuple(o.shape)} vs 期望 {tuple(r.shape)}")
        _FAILED.append(label)
        return False
    err = (o - r).abs().max().item() if o.numel() else 0.0
    ok = bool(torch.allclose(o, r, atol=atol, rtol=rtol, equal_nan=True))
    print(f"{'✓' if ok else '✗'} {label}: max |err| = {err:.3g}")
    if not ok:
        _FAILED.append(label)
        print("  out =", o.flatten()[:16].tolist())
        print("  ref =", r.flatten()[:16].tolist())
    return ok


_CHECKED = []


def _report():
    if _CHECKED:
        print(f"\n{len(_CHECKED) - len(_FAILED)} / {len(_CHECKED)} 个 check 通过 · device = {DEVICE}")
    else:
        print(f"(跑完了, 但一个 check 都没调 —— 文件末尾加 `if __name__ == \"__main__\":` 造输入, "
              f"用 check(out, ref) 对答案 · device = {DEVICE})")
    if _FAILED:
        sys.stdout.flush()
        os._exit(1)


builtins.DEVICE = DEVICE
builtins.check = check
if DEVICE == "cpu":
    torch.Tensor.cuda = lambda self, *a, **k: self      # .cuda() 原样返回, 别在没 GPU 的机器上炸

if __name__ == "__main__":
    path = sys.argv[1]
    sys.argv = sys.argv[1:]
    # 和 `python sol.py` 一样: 脚本所在目录排 sys.path 第一位, 而不是 dashboard/
    sys.path[0] = str(__import__("pathlib").Path(path).resolve().parent)
    atexit.register(_report)
    runpy.run_path(path, run_name="__main__")
