import type { Challenge, ImplLevel } from './types'

// ---- 首页的分组: LeetGPU 路线(data/roadmap.ts) + 路线外的题 ----------
// 路线不在看板里另存一份 —— 文档站的 <LeetGPURoadmap /> 和这里读的是同一个文件, 改一处两边都变。
// 路线没覆盖到的题按难度归进三组「路线外」, 默认折起来、不算进专题熟练度。

export type Impl = 'torch' | 'triton'

/** 和 data/roadmap.ts 同形状(这里只声明用到的字段, 不 import 它的类型, 测试好造) */
export interface RoadmapStage {
  title: string
  groups: { key: string; title: string; desc?: string; items: { id: number; impl: Impl[]; note?: string; optional?: boolean }[] }[]
}

export interface PlanItem {
  id: number
  title: string
  difficulty: string
  /** 路线要求的实现等级; 路线外的题是空数组 */
  impl: Impl[]
  note?: string
  optional?: boolean
}

export interface PlanGroup {
  key: string
  name: string
  stage: string
  desc?: string
  items: PlanItem[]
  /** 路线外的组: 折在最底下, 不进专题熟练度和时间轴分母 */
  extra?: boolean
}

const DIFFS = ['easy', 'medium', 'hard'] as const
const DIFF_CN: Record<string, string> = { easy: 'Easy', medium: 'Medium', hard: 'Hard' }

export function buildPlan(roadmap: RoadmapStage[], challenges: Challenge[]): PlanGroup[] {
  const byId = new Map(challenges.map((c) => [c.id, c]))
  const info = (id: number) => byId.get(id) || { id, title: `#${id}`, difficulty: '' }
  const groups: PlanGroup[] = []
  const inRoadmap = new Set<number>()
  for (const st of roadmap) {
    for (const g of st.groups) {
      groups.push({
        key: g.key, name: g.title, stage: st.title, desc: g.desc,
        items: g.items.map((it) => {
          inRoadmap.add(it.id)
          const c = info(it.id)
          return { id: it.id, title: c.title, difficulty: c.difficulty, impl: it.impl, note: it.note, optional: it.optional }
        }),
      })
    }
  }
  const rest = challenges.filter((c) => !inRoadmap.has(c.id)).sort((a, b) => a.id - b.id)
  for (const d of DIFFS) {
    const items = rest.filter((c) => c.difficulty === d)
      .map((c) => ({ id: c.id, title: c.title, difficulty: c.difficulty, impl: [] as Impl[] }))
    if (items.length) groups.push({ key: `extra-${d}`, name: DIFF_CN[d], stage: '路线外', items, extra: true })
  }
  // 清单里难度对不上那三档的(以后 LeetGPU 加了新档)兜底进一组, 别悄悄丢题
  const odd = rest.filter((c) => !(DIFFS as readonly string[]).includes(c.difficulty))
  if (odd.length) {
    groups.push({ key: 'extra-other', name: '其他', stage: '路线外', extra: true,
      items: odd.map((c) => ({ id: c.id, title: c.title, difficulty: c.difficulty, impl: [] })) })
  }
  return groups
}

/**
 * 路线要求的一级算不算做到了。
 *   torch  = 写对就行, 所以写过**任何**一种实现都算(triton 解法写对了, 正确性当然也有了)
 *   triton = 要 kernel, Triton 或 CUDA 都算(路线里写的就是「Triton(或 CUDA)」)
 */
export function implMet(req: Impl, have: readonly ImplLevel[] | undefined): boolean {
  const h = have || []
  return req === 'torch' ? h.length > 0 : h.includes('triton') || h.includes('cuda')
}

/** 一组的实现进度: 路线上每个 (题, 等级) 算一格, 同一题在组里出现两次就算两格 */
export function implProgress(g: PlanGroup, haveOf: (id: number) => readonly ImplLevel[] | undefined) {
  let need = 0, met = 0
  for (const it of g.items) for (const r of it.impl) { need++; if (implMet(r, haveOf(it.id))) met++ }
  return { need, met }
}

/** 一组里不重复的题号(同一题在组里只算一次) */
export const groupIds = (g: PlanGroup) => [...new Set(g.items.map((it) => it.id))]
