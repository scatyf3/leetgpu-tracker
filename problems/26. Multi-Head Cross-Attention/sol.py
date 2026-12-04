import torch
import math


# Q, K, V, output are tensors on the GPU
def solve(
    Q: torch.Tensor,       # [M, H, D]
    K: torch.Tensor,       # [N, H, D]
    V: torch.Tensor,       # [N, H, D]
    output: torch.Tensor,  # [M, H, D]
    M: int,
    N: int,
    H: int,
    D: int,
):
    # 交换维度用 transpose；reshape 只改 shape、不搬数据
    q = Q.transpose(0, 1)                                    # [H, M, D]
    k = K.transpose(0, 1)                                    # [H, N, D]
    v = V.transpose(0, 1)                                    # [H, N, D]
    attn = torch.softmax(torch.matmul(q, k.transpose(-1, -2)) / math.sqrt(D), dim=-1)   # [H, M, N]
    o = torch.matmul(attn, v)                                # [H, M, D]
    output.copy_(o.transpose(0, 1))                          # [M, H, D]；copy_ 接受不连续的 tensor
