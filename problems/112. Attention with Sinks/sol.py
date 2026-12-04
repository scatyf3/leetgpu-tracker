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
    num_sinks: int,
    window_size: int,
):
    attn = torch.matmul(Q, K.transpose(-1, -2)) / math.sqrt(d)    # [M, M]

    # 写「能看哪些」，最后一次取反
    i = torch.arange(M, device=Q.device)[:, None]                  # [M, 1] query
    j = torch.arange(M, device=Q.device)[None, :]                  # [1, M] key
    causal = j <= i                                                # 不看未来
    sink = j < num_sinks                                           # 前 num_sinks 列
    window = (i - j) < window_size                                 # 最近 window_size 个（含自己）
    allowed = causal & (sink | window)                             # [M, M] bool

    attn = attn.masked_fill(~allowed, float('-inf'))
    attn = torch.softmax(attn, dim=-1)                             # 沿 key 方向
    torch.matmul(attn, V, out=output)                              # [M, d]
