import torch
import triton
import triton.language as tl


@triton.jit
def partial_sum_kernel(input, partials, n_elements, BLOCK_SIZE: tl.constexpr):
    pid = tl.program_id(axis=0)
    num_programs = tl.num_programs(axis=0)
    acc = tl.zeros((BLOCK_SIZE,), dtype=tl.float32)
    # 跨步循环：pid 0 读第 0、P、2P… 块，pid 1 读第 1、P+1… 块
    for start in range(pid * BLOCK_SIZE, n_elements, num_programs * BLOCK_SIZE):
        offset = start + tl.arange(0, BLOCK_SIZE)
        acc += tl.load(input + offset, mask=offset < n_elements, other=0.)
    tl.store(partials + pid, tl.sum(acc, axis=0))


def solve(input: torch.Tensor, output: torch.Tensor, N: int):
    BLOCK_SIZE = 1024
    x, n = input, N
    while n > 1:
        num_blocks = triton.cdiv(n, BLOCK_SIZE)
        partials = torch.empty(num_blocks, device=x.device, dtype=torch.float32)
        partial_sum_kernel[(num_blocks,)](x, partials, n, BLOCK_SIZE)
        x, n = partials, num_blocks
    output.copy_(x)
