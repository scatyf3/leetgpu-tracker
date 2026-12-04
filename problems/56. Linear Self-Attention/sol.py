import torch


# Q, K, V, output are tensors on the GPU
def solve(Q: torch.Tensor, K: torch.Tensor, V: torch.Tensor, output: torch.Tensor, M: int, d: int):
    # Q/K/V: (M,d)
    # phi = elu(x)+1
    # clamp to avoid nan
    phi_q = torch.where(Q <= 0, torch.exp(Q.clamp(max=0)), Q + 1)
    phi_k = torch.where(K <= 0, torch.exp(K.clamp(max=0)), K + 1)
    S = torch.matmul(phi_k.transpose(-1,-2),V)
    unnorm_o = torch.matmul(phi_q,S)
    sum_k=torch.sum(phi_k,dim=0) # sum over seq (j), not over d -> (d,)
    # phi_q (M,d)@(d,) ->(M,)
    norm = torch.matmul(phi_q,sum_k)
    output.copy_(unnorm_o/norm.unsqueeze(-1))
