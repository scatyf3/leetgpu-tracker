import torch
import math


def solve(
    Q: torch.Tensor,           # [T, d]
    K: torch.Tensor,           # [T, d]
    V: torch.Tensor,           # [T, d]
    cu_seqlens: torch.Tensor,  # [S + 1] int32
    output: torch.Tensor,      # [T, d]
    T: int,
    d: int,
    S: int,
):
    attn = torch.matmul(Q, K.transpose(-1, -2)) / math.sqrt(d)    # [T, T]
    i = torch.arange(T, device=Q.device)[:, None]                  # [T, 1] query
    j = torch.arange(T, device=Q.device)[None, :]                  # [1, T] key
    causal = j <= i
    # 每个位置属于第几条序列：编号 [0, 1, 2] 按长度 [3, 2, 1] 展开 → [0, 0, 0, 1, 1, 2]
    seg = torch.repeat_interleave(torch.arange(S, device=Q.device), cu_seqlens.diff())   # [T]
    allowed = (seg[:, None] == seg[None, :]) & causal              # 同一条序列 & 因果
    attn = attn.masked_fill(~allowed, float('-inf'))
    attn = torch.softmax(attn, dim=-1)
    torch.matmul(attn, V, out=output)                              # [T, d]
