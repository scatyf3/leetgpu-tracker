import torch
import triton
import triton.language as tl


@triton.jit
def max_kernel(input, partial_max, N, BLOCK_SIZE: tl.constexpr):
    input = input.to(tl.pointer_type(tl.float32))
    pid = tl.program_id(axis=0)
    offset=pid*BLOCK_SIZE+tl.arange(0,BLOCK_SIZE)
    mask=offset<N
    tiled_input = tl.load(input+offset,mask=mask,other=float("-inf")) #other
    max_elem=tl.max(tiled_input)
    tl.store(partial_max+pid,max_elem)

@triton.jit
def sum_kernel(input, partial_max, partial_sum, N, BLOCK_SIZE: tl.constexpr,small_buffer_size:tl.constexpr):
    input = input.to(tl.pointer_type(tl.float32))
    pid = tl.program_id(axis=0)
    offset=pid*BLOCK_SIZE+tl.arange(0,BLOCK_SIZE)
    max_offset=tl.arange(0,small_buffer_size)
    max_mask = max_offset<small_buffer_size
    max_array=tl.load(partial_max+max_offset,mask=max_mask,other=float("-inf"))
    global_max=tl.max(max_array)
    mask=offset<N
    tiled_input = tl.load(input+offset,mask=mask,other=float("-inf"))  # exp后=0 => exp前无限
    #other=float("inf") when
    tiled_input=tiled_input-global_max
    tl.store(partial_sum+pid,tl.sum(tl.exp(tiled_input)))



@triton.jit
def softmax_kernel(input,  partial_max,partial_sum,output, N, BLOCK_SIZE: tl.constexpr,small_buffer_size:tl.constexpr):
    input = input.to(tl.pointer_type(tl.float32))
    pid = tl.program_id(axis=0)
    # load max
    max_offset=tl.arange(0,small_buffer_size)
    max_mask = max_offset<small_buffer_size
    max_array=tl.load(partial_max+max_offset,mask=max_mask,other=float("-inf"))
    global_max=tl.max(max_array)
    # load sum
    sum_offset=tl.arange(0,small_buffer_size)
    sum_array=tl.load(partial_sum+sum_offset,mask=max_mask,other=0)
    global_sum=tl.sum(sum_array)
    # load input
    offset=pid*BLOCK_SIZE+tl.arange(0,BLOCK_SIZE)
    mask=offset<N
    tiled_input = tl.load(input+offset,mask=mask,other=0) #other
    tl.store(output+offset,tl.exp(tiled_input-global_max)/global_sum,mask=mask)

# input, output are tensors on the GPU
def solve(input: torch.Tensor, output: torch.Tensor, N: int):
    BLOCK_SIZE=1024
    num_block=triton.cdiv(N,BLOCK_SIZE)
    # torch.full(size, fill_value, dtype=..., device=...)   # 用指定值填满
    # allocate tensor with size num_block and pad to at least 16
    small_buffer_size=triton.next_power_of_2(num_block)
    partial_max = torch.full((small_buffer_size,), float("-inf"), dtype=input.dtype, device=input.device) 
    partial_sum = torch.full((small_buffer_size,), 0, dtype=input.dtype, device=input.device) 
    max_kernel[(num_block,)](input,partial_max,N,BLOCK_SIZE)
    # print(partial_max)
    # tensor([3., -inf, -inf, -inf, -inf, -inf, -inf, -inf, -inf, -inf, -inf, -inf, -inf, -inf, -inf, -inf],
    sum_kernel[(num_block,)](input,partial_max,partial_sum,N,BLOCK_SIZE,small_buffer_size)
    # print(partial_sum)
    # tensor([52.3358,  0.0000,  0.0000,  0.0000,  0.0000,  0.0000,  0.0000,  0.0000, 0.0000,  0.0000,  0.0000,  0.0000,  0.0000,  0.0000,  0.0000,  0.0000], device='cuda:0')
    softmax_kernel[(num_block,)](input,partial_max,partial_sum,output,N,BLOCK_SIZE,small_buffer_size)
