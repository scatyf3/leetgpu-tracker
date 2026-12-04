import torch


# input = [gate | up]，长度 N；* 是逐元素乘
def solve(input: torch.Tensor, output: torch.Tensor, N: int):
    half = N // 2
    x1 = input[:half]                 # gate
    x2 = input[half:]                 # up
    x1 = x1 * torch.sigmoid(x1)       # SiLU，等价于 torch.nn.functional.silu(x1)
    output.copy_(x1 * x2)             # output 长度是 N/2
