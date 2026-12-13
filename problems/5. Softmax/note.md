# Softmax

> [LeetGPU #5](https://leetgpu.com/challenges/softmax) · triton · 一维 softmax · 前置是 [Reduction](../4.%20Reduction/note.md)（这题 = 两次跨块归约 + 一次逐元素）

## 思路

三个 kernel，grid 都是 `(num_block,)`，解法见 `sol_triton.py`：

1. `max_kernel`：每块求 max，写进 `partial_max[pid]`
2. `sum_kernel`：读全部 `partial_max` 得到全局 max，每块求 `sum(exp(x - max))`，写进 `partial_sum[pid]`
3. `softmax_kernel`：读全局 max 和全局 sum，逐元素写 `exp(x - max) / sum`

## 小 buffer（partial_max / partial_sum）的三条要点

### 1. `small_buffer_size = triton.next_power_of_2(num_block)`

- 必须是 2 的幂的是 **kernel 里 `tl.arange(0, small_buffer_size)` 的长度**（`tl.arange` 只收 2 的幂），且要 ≥ `num_block`
- **buffer 本身不必**补到 2 的幂：分配 `num_block` 个，读的时候用 mask 挡掉多出来的位置也行
- `next_power_of_2(1) = 1`，不会"至少补到 16"

### 2. 每个小 buffer 都要考虑 mask 和 other

读的长度 > 真实有效个数，多出来的位置必须是"不影响结果"的值：

- max 的 buffer：`-inf`
- sum 的 buffer：`0`
- `sum_kernel` 里 input 的 `other=-inf`：`exp(-inf - max) = 0`，等于没加

注意：我现在写的 `max_mask = max_offset < small_buffer_size` **恒为 True**（arange 长度正好是 `small_buffer_size`），`other` 永远用不到。现在结果对，是靠第 3 条 `torch.full` 预填的值。正确的 mask 应该是 `max_offset < num_block`（要把 `num_block` 传进 kernel）。

### 3. 分配用 `torch.full`

和第 2 条是二选一的关系，选一种就够：

| 做法 | buffer 分配 | load 时 |
|---|---|---|
| A：预填 | `torch.full((next_pow2,), -inf / 0)` | 不需要 mask |
| B：mask | `torch.empty(num_block)` | `mask = offs < num_block`，`other = -inf / 0` |

- 现在的写法是 A：mask 恒真，所以**必须** `torch.full`；换成 `torch.empty`，补齐位置是垃圾值，会被读进 max / sum
- B 更干净：不用补齐，也省一次 fill

## 规模大时的问题

每个 program 都把整个 `partial_max` / `partial_sum` 读一遍再归约，总量约 `num_block²`。N = 1 亿时 `num_block ≈ 10 万`，每个 program 要对长 131072 的 arange 归约，寄存器压力大、也慢。

改法：

- 中间加一个只开 1 个 program 的 kernel，把 partial 归约成全局 max / sum **标量**，后面的 kernel 只读这个标量
- 或者 1 个 program 里用 for 循环分块扫 partial（同 [Reduction](../4.%20Reduction/note.md) 写法 2 的 `sum_partials_kernel`）

LeetGPU 的规模一般能过，但写法上值得记住。
