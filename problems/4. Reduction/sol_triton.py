import torch
import triton
import triton.language as tl


@triton.jit
def reduce_atomic_kernel(input, output, n_elements, BLOCK_SIZE: tl.constexpr):
    # pid = 1
    pid = tl.program_id(axis=0)

    # 1 * 4 + [0, 1, 2, 3] = [4, 5, 6, 7]
    offset = pid * BLOCK_SIZE + tl.arange(0, BLOCK_SIZE)

    # [4, 5, 6, 7] < 7 = [T, T, T, F]
    mask = offset < n_elements

    # 求和时越界位置填 0，加上去不影响结果（求 max 时填 -inf）
    # x = [5, 6, 7, 0]
    x = tl.load(input + offset, mask=mask, other=0.)

    # 块内归约：一个 program 内部，编译器负责
    # partial = 18
    partial = tl.sum(x, axis=0)

    # 跨 program 归约：两个 program 都往同一个 output 上加
    # pid 0 加 10，pid 1 加 18，先后顺序不定，最后 output = 28
    tl.atomic_add(output, partial)


def solve(input: torch.Tensor, output: torch.Tensor, N: int):
    BLOCK_SIZE = 1024
    # atomic 是往上加，必须先清零
    output.zero_()
    grid = (triton.cdiv(N, BLOCK_SIZE),)
    reduce_atomic_kernel[grid](input, output, N, BLOCK_SIZE)
