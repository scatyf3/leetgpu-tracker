import torch


# x, W_qkv, cos_sin_cache, positions, K_cache, V_cache, Q_out are tensors on the GPU
def solve(
    x: torch.Tensor,              # [B, d_model]
    W_qkv: torch.Tensor,          # [d_model, (H_q + 2 * H_kv) * D]
    cos_sin_cache: torch.Tensor,  # [S_max, D]
    positions: torch.Tensor,      # [B]
    K_cache: torch.Tensor,        # [B, H_kv, S_max, D]
    V_cache: torch.Tensor,
    Q_out: torch.Tensor,          # [B, H_q, D]
    B: int,
    d_model: int,
    H_q: int,
    H_kv: int,
    D: int,
    S_max: int,
):
    # 投影，再拆出 head 维
    qkv = torch.matmul(x, W_qkv)                      # [B, (H_q + 2 * H_kv) * D]
    qkv = qkv.view(B, H_q + 2 * H_kv, D)

    # 每个 batch 取自己位置那一行；前半 cos、后半 sin
    cur_pos = cos_sin_cache[positions, :]             # [B, D]
    half = D // 2
    cos = cur_pos[:, :half]                           # 沿最后一维切
    sin = cur_pos[:, half:]
    cos = torch.cat([cos, cos], dim=-1)[:, None, :]   # [B, 1, D]：补到长度 D，补 head 维
    sin = torch.cat([sin, sin], dim=-1)[:, None, :]

    q = qkv[:, :H_q, :]                               # [B, H_q, D]
    k = qkv[:, H_q:H_q + H_kv, :]                     # [B, H_kv, D]
    v = qkv[:, H_q + H_kv:H_q + 2 * H_kv, :]          # [B, H_kv, D]

    q_rot = torch.cat([-q[:, :, half:], q[:, :, :half]], dim=-1)
    q = q * cos + q_rot * sin
    k_rot = torch.cat([-k[:, :, half:], k[:, :, :half]], dim=-1)
    k = k * cos + k_rot * sin

    # 原地写回；batch 维也用索引张量，和 positions 逐位配对
    batch_idx = torch.arange(B, device=positions.device)   # [0, 1, ..., B-1]
    K_cache[batch_idx, :, positions, :] = k
    V_cache[batch_idx, :, positions, :] = v
    Q_out.copy_(q.view(B, H_q, D))
