import torch


def sample(probs, r):                                   # 逆 CDF：第一个 cdf > r 的位置
    cdf = torch.cumsum(probs, dim=0)
    idx = torch.searchsorted(cdf, r.reshape(1), right=True)
    return idx.clamp(max=probs.numel() - 1)             # 浮点误差可能让 cdf[-1] < r


# draft_tokens, draft_probs, target_probs, uniform_samples, output_tokens are tensors on the GPU
def solve(
    draft_tokens: torch.Tensor,     # [B, T] int32
    draft_probs: torch.Tensor,      # [B, T, V]
    target_probs: torch.Tensor,     # [B, T, V]
    uniform_samples: torch.Tensor,  # [B, T+1]，最后一列给 resample / bonus
    output_tokens: torch.Tensor,    # [B, T+1] int32
    B: int,
    T: int,
    V: int,
):
    output_tokens.zero_()                               # 没写到的位置要是 0
    for b in range(B):
        accept_len = 0
        for i in range(T):
            t = draft_tokens[b, i]
            acceptance_rate = min(1.0, (target_probs[b, i, t] / draft_probs[b, i, t]).item())
            if uniform_samples[b, i] < acceptance_rate:
                # accept
                output_tokens[b, i] = t
                accept_len += 1
            else:
                # reject: 从 max(0, q - p) 归一化后重新采样
                adj = torch.clamp(target_probs[b, i] - draft_probs[b, i], min=0)
                if adj.sum() > 0:
                    adj = adj / adj.sum()
                else:
                    adj = torch.full_like(adj, 1.0 / V)
                output_tokens[b, i] = sample(adj, uniform_samples[b, T])
                break
        if accept_len == T:
            # bonus: 从 q_{T-1} 采样
            output_tokens[b, T] = sample(target_probs[b, T - 1], uniform_samples[b, T])
