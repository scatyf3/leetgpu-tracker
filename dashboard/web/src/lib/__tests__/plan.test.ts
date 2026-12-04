import { describe, expect, it } from 'vitest'
import { buildPlan, groupIds, implMet, implProgress, type RoadmapStage } from '../plan'

const roadmap: RoadmapStage[] = [
  { title: '1. 概念', groups: [{ key: 'attn', title: 'Attention', items: [
    { id: 6, impl: ['torch', 'triton'], note: 'fa' },
    { id: 12, impl: ['torch'] },
  ] }] },
  { title: '2. Kernel', groups: [{ key: 'k', title: 'kernel', items: [
    { id: 6, impl: ['triton'] },
    { id: 4, impl: ['triton'], optional: true },
  ] }] },
]
const challenges = [
  { id: 1, title: 'Vector Addition', difficulty: 'easy' },
  { id: 4, title: 'Reduction', difficulty: 'medium' },
  { id: 6, title: 'Softmax Attention', difficulty: 'medium' },
  { id: 12, title: 'Multi-Head Attention', difficulty: 'hard' },
  { id: 9, title: 'Weird', difficulty: 'insane' },
  { id: 3, title: 'Matrix Transpose', difficulty: 'easy' },
]

describe('buildPlan', () => {
  const plan = buildPlan(roadmap, challenges)
  it('路线的组按原顺序, 标题和难度从清单补上', () => {
    expect(plan.slice(0, 2).map((g) => g.key)).toEqual(['attn', 'k'])
    expect(plan[0].items[0]).toMatchObject({ id: 6, title: 'Softmax Attention', difficulty: 'medium', impl: ['torch', 'triton'] })
    expect(plan[1].items[1].optional).toBe(true)
  })
  it('路线外的题按难度分组, 题号升序, 标 extra', () => {
    const extra = plan.filter((g) => g.extra)
    expect(extra.map((g) => g.key)).toEqual(['extra-easy', 'extra-other'])
    expect(extra[0].items.map((i) => i.id)).toEqual([1, 3])
  })
  it('认不出的难度进「其他」, 不丢题', () => {
    expect(plan.find((g) => g.key === 'extra-other')!.items.map((i) => i.id)).toEqual([9])
  })
  it('清单里没有的题号用 #id 占位', () => {
    const p = buildPlan([{ title: 's', groups: [{ key: 'x', title: 'x', items: [{ id: 999, impl: ['torch'] }] }] }], [])
    expect(p[0].items[0].title).toBe('#999')
  })
})

describe('implMet', () => {
  it('torch = 写过任何一种实现', () => {
    expect(implMet('torch', ['torch'])).toBe(true)
    expect(implMet('torch', ['triton'])).toBe(true)
    expect(implMet('torch', [])).toBe(false)
    expect(implMet('torch', undefined)).toBe(false)
  })
  it('triton = Triton 或 CUDA', () => {
    expect(implMet('triton', ['torch'])).toBe(false)
    expect(implMet('triton', ['cuda'])).toBe(true)
    expect(implMet('triton', ['torch', 'triton'])).toBe(true)
  })
})

describe('implProgress / groupIds', () => {
  const plan = buildPlan(roadmap, challenges)
  it('每个 (题, 等级) 一格', () => {
    const have: Record<number, ('torch' | 'triton')[]> = { 6: ['torch'] }
    expect(implProgress(plan[0], (id) => have[id])).toEqual({ need: 3, met: 1 })
  })
  it('组内同一题只算一次', () => {
    const g = { key: 'g', name: 'g', stage: 's', items: [{ id: 6, title: '', difficulty: '', impl: [] }, { id: 6, title: '', difficulty: '', impl: [] }] }
    expect(groupIds(g)).toEqual([6])
  })
})
