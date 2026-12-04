import torch
import triton
import triton.language as tl


@triton.jit
def vector_add_kernel(a, b, c, n_elements, BLOCK_SIZE: tl.constexpr):
    pid = tl.program_id(axis=0) # 必须要 axis=0
    # pid * BLOCK_SIZE is the start point
    # tl.arange(0, BLOCK) is an empty tensor with len=BLOCK
    # [offset,offset+1 ... offset+m]
    offset = pid * BLOCK_SIZE + tl.arange(0, BLOCK_SIZE)
    # 标准操作，mask掉不要的
    mask = offset < n_elements
    a_blk = tl.load(a + offset, mask=mask)
    b_blk = tl.load(b + offset, mask=mask)

    tl.store(c+offset,a_blk+b_blk,mask=mask)


# a, b, c are tensors on the GPU
def solve(a: torch.Tensor, b: torch.Tensor, c: torch.Tensor, N: int):
    BLOCK_SIZE = 1024
    grid = (triton.cdiv(N, BLOCK_SIZE),)
    vector_add_kernel[grid](a, b, c, N, BLOCK_SIZE)
