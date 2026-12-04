// 前端用到的几种行的形状。只写前端真读的字段 —— 真相在 server.py 的 list_problems / get_detail。

export type Familiarity = number | null

/** 实现等级: 由题目文件夹里**写过的**解法文件认出来(server.py 的 impls_of), 不手填 */
export type ImplLevel = 'torch' | 'triton' | 'cuda'

export interface Problem {
  id: number
  title: string
  difficulty?: string | null
  status?: string
  familiarity?: number | string | null
  patterns: string[]
  techniques: string[]
  impls: ImplLevel[]
  paused?: string | null
  due?: string | null
  last_review?: string | null
  stability?: number | null
  [k: string]: unknown
}

/** LeetGPU 全量题目清单的一行(/api/challenges) */
export interface Challenge {
  id: number
  title: string
  difficulty: string
  access?: string
}

// 只有一个牌组。queue.ts 原样搬自 leetcode/tracker, 那边还有个语法牌组, 类型留着兼容
export type Deck = 'problems' | 'syntax'
export type QueueMode = 'fsrs' | 'order' | 'random'

/** edits.jsonl 的一行(只记 diff) */
export interface Edit {
  id: number
  field: string
  from?: unknown
  to?: unknown
  date?: string
  ts?: number
}
