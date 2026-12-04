import torch
import math


def solve(
    Q: torch.Tensor, K: torch.Tensor, V: torch.Tensor, output: torch.Tensor,
    num_q_heads: int, num_kv_heads: int, seq_len: int, head_dim: int,
):
    # Q: [H_q, S, D]；K/V: [H_kv, S, D]
    q_div_kv = num_q_heads // num_kv_heads
    # 第 i 个 Q head 用第 i // q_div_kv 个 KV head：组号在前、组内序号在后
    q = Q.view(num_kv_heads, q_div_kv, seq_len, head_dim)
    k = K.reshape(num_kv_heads, 1, seq_len, head_dim)       # 等价于 K.unsqueeze(1)
    v = V.reshape(num_kv_heads, 1, seq_len, head_dim)
    kt = k.transpose(2, 3)
    # batch 维广播从右往左对齐：(H_kv, q_div_kv) 对 (H_kv, 1)
    attn = torch.matmul(q, kt) / math.sqrt(head_dim)        # [H_kv, q_div_kv, S, S]
    attn_norm = torch.softmax(attn, dim=-1)
    out = torch.matmul(attn_norm, v)                         # [H_kv, q_div_kv, S, D]
    out = out.reshape(num_q_heads, seq_len, head_dim)
    output.copy_(out)
