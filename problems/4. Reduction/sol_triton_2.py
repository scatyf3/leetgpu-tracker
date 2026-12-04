import torch
import triton
import triton.language as tl


# ---------- 第一次归约：每个 program 把自己那块加成一个数 ----------
@triton.jit
def partial_sum_kernel(input, partials, n_elements, BLOCK_SIZE: tl.constexpr):
    # 我是第几个 program
    # 例：pid = 1
    pid = tl.program_id(axis=0)

    # 本 program 负责的下标
    # 例：[4, 5, 6, 7]
    # offset = pid + tl.arange(0, BLOCK_SIZE)
    offset = pid * BLOCK_SIZE + tl.arange(0, BLOCK_SIZE)   # ✓


    # 例：[T, T, T, F]
    mask = offset < n_elements

    # 读一整块；越界位置要填一个"加上去不影响结果"的值
    # 例：x = [5, 6, 7, 0]
    x = tl.load(input+offset, mask=mask, other=0)

    # 块内求和，写进 partials 里属于自己的那一格
    # 例：partials[1] = 18
    tl.store(partials+pid, tl.sum(x))





# ---------- 第二次归约：1 个 program 把所有 partials 加成一个数 ----------
@triton.jit
def sum_partials_kernel(partials, output, n, BLOCK_SIZE: tl.constexpr):
    # 累加器：长度 BLOCK_SIZE 的全 0 向量，用 float32
    # acc = tl.range(0,BLOCK_SIZE)
    acc = tl.zeros((BLOCK_SIZE,), dtype=tl.float32)

    # partials 可能比一个块长，按 BLOCK_SIZE 一段一段扫
    # 例：n = 2，只扫一段，start = 0
    for start in range(0, n, BLOCK_SIZE):
        # 例：[0, 1, 2, 3]
        offset = tl.arange(0,BLOCK_SIZE)
        mask =  start + offset < n   # not  offset < n // BLOCK_SIZE
        # 例：读到 [10, 18, 0, 0]，加进 acc
        acc += tl.load(partials+start+offset, mask=mask, other=0)

    # acc 收成一个标量写进 output
    # 例：output = 28
    tl.store(output, tl.sum(acc, axis=0))


# input, output are tensors on the GPU
def solve(input: torch.Tensor, output: torch.Tensor, N: int):
    BLOCK_SIZE = 1024

    # 第一次归约要几个 program
    # 例（BLOCK_SIZE = 4）：num_blocks = 2
    # num_blocks = N//BLOCK_SIZE
    num_blocks = triton.cdiv(N, BLOCK_SIZE)

    # 放部分和的中间 buffer：长度 num_blocks，float32，和 input 在同一个设备上
    # partials = tl.zeros((num_blocks,), dtype=tl.float32)
    partials = torch.empty(num_blocks, device=input.device, dtype=torch.float32)
    # host不能用tl

    # 第一次归约：grid 是多少？
    partial_sum_kernel[(num_blocks,)](input, partials, N, BLOCK_SIZE)

    # 第二次归约：只启动 1 个 program，grid 怎么写？
    sum_partials_kernel[(1,)](partials, output, num_blocks, BLOCK_SIZE)
