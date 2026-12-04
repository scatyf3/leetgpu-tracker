import torch
import math


# Q, K, V, output are tensors on the GPU
def solve(
    Q: torch.Tensor, K: torch.Tensor, V: torch.Tensor, output: torch.Tensor, M: int, N: int, d: int
):
    '''
    Q: M×d
    K: N×d
    V: N×d
    '''
    torch.matmul(torch.softmax(torch.matmul(Q,K.transpose(-1,-2))/math.sqrt(d),dim=-1),V,out=output)
