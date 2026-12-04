import torch
import math

# Q, K, V, output are tensors on the GPU
def solve(Q: torch.Tensor, K: torch.Tensor, V: torch.Tensor, output: torch.Tensor, M: int, d: int):
    
    attn_raw = torch.matmul(Q,K.transpose(-1,-2))/math.sqrt(d)
    
    q_pos = torch.arange(M,device=Q.device).unsqueeze(1)
    kv_pos = torch.arange(M,device=K.device).unsqueeze(0)

    casual_allowed = q_pos>=kv_pos
    attn_raw_masked = attn_raw.masked_fill(~casual_allowed,float("-inf"))
    attn_normed = torch.softmax(attn_raw_masked,dim=-1)
    out = torch.matmul(attn_normed,V)
    output.copy_(out)
