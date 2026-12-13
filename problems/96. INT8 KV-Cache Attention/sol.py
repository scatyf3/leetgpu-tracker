import torch
import math

# Q, K_int8, V_int8, k_scale, v_scale, output are tensors on the GPU
def solve(
    Q: torch.Tensor, # (1,num_heads*head_dim)
    K_int8: torch.Tensor, #  (num_heads,seq_len,head_dim)
    V_int8: torch.Tensor, # (num_heads,seq_len,head_dim)
    # channel wise quantization
    k_scale: torch.Tensor, # (num_heads,seq_len)
    v_scale: torch.Tensor, # (num_heads,seq_len)
    output: torch.Tensor, # (1,num_heads*head_dim)
    num_heads: int,
    seq_len: int,
    head_dim: int,
):
    # tranpose q into mha shape
    Q=Q.reshape(1,num_heads,head_dim)
    Q=Q.transpose(0,1)
    # q:(num_heads,1,head_dim)
    # K_dequant=scale*K_int8
    # V_dequant=scale*V_int8
    k_scale=torch.unsqueeze(k_scale,dim=-1) # (num_heads,seq_len,1)
    v_scale=torch.unsqueeze(v_scale,dim=-1)
    K_dequant=k_scale*K_int8 #  (num_heads,seq_len,head_dum)
    V_dequant=v_scale*V_int8

    # normal MHA
    attn=torch.softmax(torch.matmul(Q,K_dequant.transpose(-1,-2))/math.sqrt(head_dim),dim=-1)
    out=torch.matmul(attn,V_dequant) # (num_heads,seq_len,head_dim)
    out=out.transpose(0,1)
    out=out.reshape(num_heads,head_dim)

    output.copy_(out)


def ref_fn(Q, K_int8, V_int8, k_scale, v_scale, H, S, D):
    Kf = K_int8.float() * k_scale[..., None]
    Vf = V_int8.float() * v_scale[..., None]
    scores = (Q.view(H, 1, D) @ Kf.transpose(-1, -2)) / math.sqrt(D)
    return (scores.softmax(-1) @ Vf).view(H, D)


if __name__ == "__main__":
    # 题面 Example: num_heads=1, 三个 score 全相等, 所以 softmax 怎么缩放都是 1/3 —— 这组抓不到缩放写错
    Q = torch.ones(1, 4, device=DEVICE)
    K = torch.tensor([[[10, 0, 0, 0], [0, 10, 0, 0], [0, 0, 10, 0]]], dtype=torch.int8, device=DEVICE)
    V = torch.tensor([[[10, 20, 30, 40], [50, 60, 70, 80], [90, 100, 110, 120]]], dtype=torch.int8, device=DEVICE)
    ks = torch.full((1, 3), 0.1, device=DEVICE)
    vs = torch.full((1, 3), 0.1, device=DEVICE)
    out = torch.empty(1, 4, device=DEVICE)
    solve(Q, K, V, ks, vs, out, 1, 3, 4)
    check(out, torch.tensor([[5.0, 6.0, 7.0, 8.0]], device=DEVICE), name="example")

    # 随机: 多头、score 各不相同
    for H, S, D in [(4, 16, 8), (32, 256, 128)]:
        g = torch.Generator().manual_seed(0)
        Q = torch.randn(H, D, generator=g).to(DEVICE)
        K = torch.randint(-128, 128, (H, S, D), generator=g, dtype=torch.int8).to(DEVICE)
        V = torch.randint(-128, 128, (H, S, D), generator=g, dtype=torch.int8).to(DEVICE)
        ks = (torch.rand(H, S, generator=g) * 0.02 + 0.001).to(DEVICE)
        vs = (torch.rand(H, S, generator=g) * 0.02 + 0.001).to(DEVICE)
        out = torch.empty(H, D, device=DEVICE)
        solve(Q, K, V, ks, vs, out, H, S, D)
        check(out, ref_fn(Q, K, V, ks, vs, H, S, D), name=f"random H={H} S={S} D={D}")
