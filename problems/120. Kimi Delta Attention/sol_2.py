import torch


def solve(Q, K, V, alpha, beta, output, batch, seq_len, d, C=64):
    S = torch.zeros(batch, d, d, device=Q.device, dtype=Q.dtype)
    for st in range(0, seq_len, C):
        ed = min(st + C, seq_len)
        c = ed - st                                                # 最后一块可能不满 C
        q, k, v = Q[:, st:ed], K[:, st:ed], V[:, st:ed]           # (B,c,d)
        b = beta[:, st:ed]                                         # (B,c)
        # 块内累积衰减，log 空间：g_r = sum_{s<=r} log alpha_s
        g = torch.cumsum(torch.log(alpha[:, st:ed]), dim=1)        # (B,c,d)

        # 两两衰减 exp(g_r - g_s)：s <= r 时 <= 1，不会溢出；s > r 先填 -inf，exp 后为 0
        pos = torch.arange(c, device=Q.device)
        incl = pos[:, None] >= pos[None, :]                        # (c,c) 含对角
        strict = pos[:, None] > pos[None, :]                       # (c,c) 不含对角
        diff = g[:, :, None, :] - g[:, None, :, :]                 # (B,c,c,d)  r 行 s 列
        decay = torch.exp(diff.masked_fill(~incl[None, :, :, None], float('-inf')))

        # A[r,s] = beta_r * sum_c k_r k_s exp(g_r - g_s), s < r
        kk = (k[:, :, None, :] * k[:, None, :, :] * decay).sum(-1)   # (B,c,c)
        A = b[:, :, None] * kk.masked_fill(~strict, 0)
        # P[r,s] = sum_c q_r k_s exp(g_r - g_s), s <= r
        P = (q[:, :, None, :] * k[:, None, :, :] * decay).sum(-1)    # (B,c,c)

        k_dec = k * torch.exp(g)                                   # (B,c,d) gamma_r * k_r
        q_dec = q * torch.exp(g)

        # (I + A) U = beta * (V - K_dec S0)
        rhs = b[:, :, None] * (v - torch.matmul(k_dec, S))         # (B,c,d)
        I = torch.eye(c, device=Q.device, dtype=Q.dtype)
        U = torch.linalg.solve_triangular(I + A, rhs, upper=False, unitriangular=True)

        # O = Q_dec S0 + P U : (B,c,d)@(B,d,d) + (B,c,c)@(B,c,d)
        output[:, st:ed] = torch.matmul(q_dec, S) + torch.matmul(P, U)

        # S_C = Diag(gamma_C) S0 + K_end^T U
        g_last = g[:, -1:, :]                                      # (B,1,d)
        k_end = k * torch.exp(g_last - g)                          # (B,c,d) gamma_C/gamma_s * k_s
        S = torch.exp(g_last).transpose(-1, -2) * S + torch.matmul(k_end.transpose(-1, -2), U)
