import torch


# Q, cos, sin, output are tensors on the GPU
def solve(
    Q: torch.Tensor, cos: torch.Tensor, sin: torch.Tensor, output: torch.Tensor, M: int, D: int
):
    Q_cos = Q * cos                                   # 逐元素乘，[M, D]
    half = D // 2
    Q_prev = Q[:, :half]                              # 每行前一半 [M, D/2]
    Q_last = Q[:, half:]                              # 每行后一半 [M, D/2]
    Q_rot = torch.cat([-Q_last, Q_prev], dim=-1)      # 沿最后一维拼：D/2 + D/2 = D
    Q_sin = Q_rot * sin
    res = Q_cos + Q_sin
    output.copy_(res)                                 # 写进调用方给的 buffer
