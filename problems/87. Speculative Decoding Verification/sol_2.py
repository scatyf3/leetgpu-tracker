import torch


def solve(draft_tokens, draft_probs, target_probs, uniform_samples, output_tokens, B, T, V):
    dev = draft_probs.device
    rows = torch.arange(B, device=dev)
    out = torch.zeros(B, T + 1, dtype=torch.int32, device=dev)
    alive = torch.ones(B, dtype=torch.bool, device=dev)       # 到目前为止还没被拒绝
    n_acc = torch.zeros(B, dtype=torch.long, device=dev)

    for i in range(T):
        t = draft_tokens[:, i].long()
        p = draft_probs[rows, i, t]                           # [B]
        q = target_probs[rows, i, t]                          # [B]
        alive = alive & (uniform_samples[:, i] < torch.clamp(q / p, max=1.0))
        out[:, i] = torch.where(alive, draft_tokens[:, i].int(), 0)
        n_acc += alive.long()

    # 位置 n_acc 采一个 token：被拒绝 → 残差分布；全接受 → bonus，用 q_{T-1}
    j = n_acc.clamp(max=T - 1)
    q_row, p_row = target_probs[rows, j], draft_probs[rows, j]   # [B, V]
    rejected = (n_acc < T)[:, None]
    dist = torch.where(rejected, torch.clamp(q_row - p_row, min=0), q_row)
    s = dist.sum(dim=-1, keepdim=True)
    dist = torch.where(s > 0, dist / s, torch.full_like(dist, 1.0 / V))

    cdf = dist.cumsum(dim=-1)
    r = uniform_samples[:, T].contiguous().unsqueeze(-1)      # [B, 1]
    tok = torch.searchsorted(cdf, r, right=True).clamp(max=V - 1).squeeze(-1)
    out[rows, n_acc] = tok.int()
    output_tokens.copy_(out)
