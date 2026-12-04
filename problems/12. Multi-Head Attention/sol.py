import torch
import math


def solve(
    Q: torch.Tensor, K: torch.Tensor, V: torch.Tensor, output: torch.Tensor,
    N: int, d_model: int, h: int,
):
    dk = d_model // h                                # 整除

    # [N, d_model] -> [N, h, dk] -> [h, N, dk]
    # h 挪到最前当 batch，matmul 只对最后两维做矩阵乘，等效于 for each head
    q = Q.reshape(N, h, dk).transpose(0, 1)
    k = K.reshape(N, h, dk).transpose(0, 1)
    v = V.reshape(N, h, dk).transpose(0, 1)

    attn = torch.matmul(q, k.transpose(-1, -2)) / math.sqrt(dk)   # [h, N, N]
    attn_norm = torch.softmax(attn, dim=-1)

    out = torch.matmul(attn_norm, v)                 # [h, N, dk]
    out = out.transpose(0, 1).reshape(N, d_model)    # [N, h, dk] -> [N, d_model]；transpose 后不连续，用 reshape
    output.copy_(out)
