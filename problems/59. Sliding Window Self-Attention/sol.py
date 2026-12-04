import torch
import math


# Q, K, V, output are tensors on the GPU
def solve(
    Q: torch.Tensor,
    K: torch.Tensor,
    V: torch.Tensor,
    output: torch.Tensor,
    M: int,
    d: int,
    window_size: int,
):
    attn = torch.matmul(Q, K.transpose(-1, -2)) / math.sqrt(d)          # [M, M]
    full = torch.full((M, M), float('-inf'), device=Q.device)
    mask_upper = torch.triu(full, diagonal=window_size + 1)    # j - i >= w+1 的位置 -inf，其余 0
    mask_lower = torch.tril(full, diagonal=-(window_size + 1)) # i - j >= w+1 的位置 -inf，其余 0
    mask = mask_upper + mask_lower                             # 带内 0，带外 -inf
    attn = attn + mask
    attn = torch.softmax(attn, dim=-1)                         # 沿 key 方向归一化
    torch.matmul(attn, V, out=output)                          # [M, d]
