import torch
import triton
import triton.language as tl


@triton.jit
def sum_kernel(input, N, sum, BLOCK_SIZE: tl.constexpr):
    pid = tl.program_id(axis=0)
    offset = pid * BLOCK_SIZE + tl.arange(0, BLOCK_SIZE)   # 先加偏移
    mask = offset < N                                      # 再算 mask
    x = tl.load(input + offset, mask=mask, other=0)
    tl.store(sum + pid, tl.sum(x * x, axis=0))             # 只存部分平方和，不开根号


@triton.jit
def normalize(input, output, N, sum, num_blocks, gamma, beta, eps, BLOCK_SIZE: tl.constexpr):
    pid = tl.program_id(axis=0)
    # 汇总所有 block 的部分和；要求 num_blocks <= BLOCK_SIZE
    offset_sum = tl.arange(0, BLOCK_SIZE)
    mask_sum = offset_sum < num_blocks
    rms = tl.sqrt(tl.sum(tl.load(sum + offset_sum, mask=mask_sum, other=0), axis=0) / N + eps)
    # pointwise
    offset_x = pid * BLOCK_SIZE + tl.arange(0, BLOCK_SIZE)
    mask_x = offset_x < N
    x_bar = tl.load(input + offset_x, mask=mask_x, other=0) / rms
    y = gamma * x_bar + beta                               # gamma / beta 实际传进来是 float
    tl.store(output + offset_x, y, mask=mask_x)            # 先指针后值


# input, output are tensors on the GPU
def solve(
    input: torch.Tensor,
    gamma: torch.Tensor,
    beta: torch.Tensor,
    output: torch.Tensor,
    N: int,
    eps: float,
):
    BLOCK_SIZE = 1024
    num_blocks = triton.cdiv(N, BLOCK_SIZE)
    sum = torch.empty(num_blocks, device=input.device, dtype=torch.float32)
    sum_kernel[(num_blocks,)](input, N, sum, BLOCK_SIZE)
    normalize[(num_blocks,)](input, output, N, sum, num_blocks, gamma, beta, eps, BLOCK_SIZE)
