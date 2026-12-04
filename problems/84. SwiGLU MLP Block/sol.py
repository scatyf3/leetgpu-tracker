import torch


# * 是逐元素乘，torch.matmul / @ 是矩阵乘
def solve(
    x: torch.Tensor,
    W_gate: torch.Tensor,
    W_up: torch.Tensor,
    W_down: torch.Tensor,
    output: torch.Tensor,
    M: int,
    d_model: int,
    d_ffn: int,
):
    z = torch.matmul(x, W_gate)              # [M, d_ffn]
    z = z * torch.sigmoid(z)                 # SiLU
    up = torch.matmul(x, W_up)               # [M, d_ffn]
    res = torch.matmul(z * up, W_down)       # 逐元素乘后再投影回 [M, d_model]
    output.copy_(res)
