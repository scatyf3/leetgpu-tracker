import torch


# input, output are tensors on the GPU
def solve(
    input: torch.Tensor,
    gamma: torch.Tensor,
    beta: torch.Tensor,
    output: torch.Tensor,
    N: int,
    eps: float,
):
    pass


if __name__ == "__main__":
    # ▶ 运行 跑的就是这一段。DEVICE / check 由看板的启动器(dashboard/run_sol.py)提供:
    # 本机没 NVIDIA GPU 时 DEVICE = "cpu", torch 解法照样能对答案。照题面的 Example 填:
    #   x = torch.tensor([1.0, 2.0], device=DEVICE)
    #   out = torch.empty(2, device=DEVICE)
    #   solve(x, out, 2)
    #   check(out, torch.tensor([2.0, 4.0]))
    pass
