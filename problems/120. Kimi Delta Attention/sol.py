import torch


# Q, K, V, alpha, beta, output are tensors on the GPU
# KDA = gated delta rule + channel-wise decay
def solve(
    Q: torch.Tensor,
    K: torch.Tensor,
    V: torch.Tensor,
    alpha: torch.Tensor,
    beta: torch.Tensor,
    output: torch.Tensor,
    batch: int,
    seq_len: int,
    d: int,
):
    # Q, K, V, alpha, and output :(B,L,d)
    S = torch.zeros(batch, d, d, device=Q.device, dtype=Q.dtype)
    for t in range(seq_len):
        # diag => elementwise mul
        # (B,d,1) * (B,d,d),in dim=1, which is k dim
        S = alpha[:, t, :, None] * S  # diag(alpha) * s
        # qkv (B, d), slice for cur seq
        k, v, q = K[:, t], V[:, t], Q[:, t]
        #  v - S^T k
        # (B,1,d)@(B,d,d) =>(B,1,d) =>(B,d), which is V
        kS = torch.matmul(k.unsqueeze(1), S).squeeze(1)
        err = v - kS
        # update s controlled by beta
        # beta(B,1,1)
        # k(B,d) => (B, d, 1)
        # err(B,d) => (B, 1, d)
        # S(B,d,d), beta * k * err : (B,d,d)
        S = S + beta[:, t, None, None] * k[:, :, None] * err[:, None, :]
        # o : (B,d,d) @ (B,d,1) => (B,d,1) => (B,d)
        output[:, t] = torch.matmul(S.transpose(-1,-2),q.unsqueeze(-1)).squeeze(-1)
        # output[:, t] = torch.einsum('bi,bij->bj', q, S)
