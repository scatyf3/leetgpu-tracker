<script lang="ts">
// ---- 🧠 FSRS 复习面板: 看题面 -> 心里过一遍 kernel 怎么写 -> 揭晓 -> 1-4 自评 ----------------
// 照着 leetcode/tracker 的 ReviewPanel.vue 做的, 去掉了语法牌组 / 只读站同步 / 卡片批注, 只剩题目一个牌组。
// 和看板其余部分(app.js, 手写 DOM)之间只走 `host` 这一个口子。
import { defineComponent, type PropType } from 'vue'
import { api, postJSON } from '@/api'
import { esc } from '@/lib/esc'
import { fmtInterval } from '@/lib/dates'
import { highlightPython } from '@/lib/highlight'
import { RV_MODES, orderQueue } from '@/lib/queue'
import type { QuizBlock, QuizState } from '@/lib/quiz'
import type { QueueMode } from '@/lib/types'

/* eslint-disable @typescript-eslint/no-explicit-any */
export interface ReviewHost {
  /** 全部题目行(活的引用, 就地改 due 用) */
  rows: () => any[]
  /** 今天这一轮的队列: 现算 + 扣掉今天已评过的上限 */
  queue: (mode: QueueMode) => number[]
  quiz: (d: any) => { ideas: QuizBlock[]; cx: QuizState | null }
  md: (src: string) => string
  /** LeetGPU 题面 HTML -> 公式渲染好的 HTML */
  spec: (html: string) => string
  /** 重画背后的看板, 返回到期数 */
  refresh: () => number
  /** 只刷徽章, 返回到期数 */
  badge: () => number
  putMeta: (id: number, body: Record<string, unknown>) => Promise<Response>
  openStats: () => void
  /** reviews.jsonl 多了一行, 让 📈 下次重新拉 */
  reviewsChanged: () => void
}

function savedMode(): QueueMode {
  try {
    const m = localStorage.getItem('lgpu-rv-mode') as QueueMode
    if (RV_MODES.includes(m)) return m
  } catch { /* 隐私模式 */ }
  return 'fsrs'
}

export default defineComponent({
  name: 'ReviewPanel',
  props: { host: { type: Object as PropType<ReviewHost>, required: true } },

  data() {
    return {
      open: false,
      queue: [] as number[], done: 0, total: 0,
      d: null as any,                // 当前这道的详情; null = 队列空了(显示收尾屏)
      loading: false,                // 拉详情中。不加这个会先闪一下"没有到期的题"
      revealed: false,
      quiz: { ideas: [], cx: null } as { ideas: QuizBlock[]; cx: QuizState | null },
      items: [] as { name: string; md?: string; code?: string }[], active: 0,  // 揭晓后的 note / 各解法 tab
      editing: false, draft: '', amsg: '',
      note: '',                      // 顶部那行临时提示(写失败 / 已经是队尾)
      busy: false,                   // 评分->取下一题这一整段在飞。见 rate() 上面那段注释
      failMsg: '',
      deferred: [] as number[],      // 今天按过「押到队尾」的题, 按发生顺序, 可重复
      startGen: 0,                   // start() 的代号: 异步拉 carry 期间被新的 start() 顶掉就作废
      mode: savedMode(),
      MODES: [{ k: 'fsrs', label: '到期优先' }, { k: 'order', label: '顺序' }, { k: 'random', label: '随机' }] as { k: QueueMode; label: string }[],
      KEYS: 'ABCD',
      RATE: { 1: ['忘了', '想不起来'], 2: ['勉强', '想了很久'], 3: ['想起来了', '正常'], 4: ['很熟', '秒答'] } as Record<number, [string, string]>,
    }
  },

  computed: {
    metaLine(): string {
      if (!this.d) return ''
      const reps = this.d.fsrs && this.d.fsrs.reps ? `第 ${this.d.fsrs.reps + 1} 次复习` : '第一次进复习'
      return `${this.d.difficulty || '?'} · ${reps}`
    },
    // 只渲染题面。绝不碰 d.note / d.solutions —— 剧透了这个功能就没意义了
    descHtml(): string {
      if (!this.d) return ''
      return this.d.description
        ? this.host.spec(this.d.description)
        : '<p class="hint">这题没有抓到题面(problem.html 是空的)。只能靠标题回忆。</p>'
    },
    showEmpty(): boolean { return !this.d && !this.loading },
    hasQuiz(): boolean { return this.quiz.ideas.some((b) => b.state) || !!this.quiz.cx },
    quizBlocks(): QuizBlock[] {
      const b = [...this.quiz.ideas]
      if (this.quiz.cx) b.push({ key: 'cx', label: '时间 / 空间复杂度？', state: this.quiz.cx })
      return b
    },
    verdict(): { cls: string; text: string } {
      if (!this.revealed) return { cls: '', text: '' }
      const v = (st: QuizState | null) => (!st || !st.pick.length ? ''
        : st.pick.length === st.correct.length && st.pick.every((i) => st.correct.includes(i)) ? 'ok' : 'no')
      const vs = [...this.quiz.ideas.map((b) => v(b.state)), v(this.quiz.cx)].filter(Boolean)
      if (!vs.length) return { cls: '', text: '' }
      const allOk = vs.every((x) => x === 'ok')
      return { cls: allOk ? 'ok' : 'no', text: allOk ? '选择题全对' : `选择题错了 ${vs.filter((x) => x === 'no').length} 项` }
    },
    // 标签就是答案的一部分 —— 「什么模式 / 用了什么技巧」正是揭晓时该对照的东西
    tagline(): string {
      const tag = (label: string, arr?: string[]) => (arr && arr.length ? `${label} <b>${esc(arr.join(' · '))}</b>` : '')
      return [tag('模式', this.d.patterns), tag('技巧', this.d.techniques), tag('实现', this.d.impls)]
        .filter(Boolean).join('　　') || '<span class="rv-none">(还没打标签)</span>'
    },
    ideaHtml(): string {
      return this.d.answer
        ? this.host.md(this.d.answer)
        : '<span class="rv-none">还没写答案卡 —— 点右边「改一下」把刚才想的那套写进去</span>'
    },
    bodyHtml(): string {
      const item = this.items[this.active]
      if (!item) return ''
      if (item.code !== undefined) {
        return `<pre><code>${item.name.endsWith('.py') ? highlightPython(item.code) : esc(item.code)}</code></pre>`
      }
      return this.host.md(item.md || '')
    },
    preview(): Record<number, number> { return (this.d && this.d.fsrs_preview) || {} },
    emptyMsg(): string {
      if (this.failMsg) return this.failMsg
      return this.done ? `这一轮复习完了 —— 共 ${this.done} 道 🎉` : '今天没有到期的题 🎉'
    },
  },

  methods: {
    fmtInterval,

    // 把当前队列快照发给后端存成 dashboard/session.json。只有 deferred 会被 start() 读回来
    syncSession() {
      postJSON('/api/review/session', {
        open: this.open, mode: this.mode, done: this.done, total: this.total,
        current: this.d ? this.d.id : null, queue: this.queue, deferred: this.deferred,
      }).catch(() => { /* 存不上就算了, 这不是数据源 */ })
    },

    // 队列每次现算, 但今天这一轮里有两类题不能因为关掉重开就走样(见 server.review_carry):
    //   押过队尾的 -> 挪回队尾; 今天最后一次评 1 的 -> due 已是明天, 追加到队尾。
    async start() {
      const gen = ++this.startGen
      this.host.badge()
      this.open = true
      this.d = null
      this.loading = true
      let carry: { deferred?: number[]; again?: number[] } = { deferred: [], again: [] }
      try {
        carry = await api('/api/review/carry')
      } catch (e) {
        console.error('[review] 拉今天的押队尾/评 1 记录失败, 按现算队列来', e)
      }
      if (gen !== this.startGen || !this.open) return
      this.loading = false
      const queue = this.host.queue(this.mode)
      const inDeck = new Set(this.host.rows().map((p) => p.id))
      const deferred = (carry.deferred || []).filter((id) => inDeck.has(id))
      const tail = [...new Set([...deferred].reverse())].reverse().filter((id) => queue.includes(id))
      const again = (carry.again || []).filter((id) => inDeck.has(id) && !queue.includes(id))
      this.queue = [...queue.filter((id) => !tail.includes(id)), ...tail, ...again]
      this.done = 0
      this.total = this.queue.length
      this.deferred = deferred
      this.next()
    },

    close() {
      this.open = false
      this.d = null
      this.editing = false
      this.syncSession()
    },
    toStats() { this.close(); this.host.openStats() },

    // 拉详情要是失败, 绝不能让 this.d / revealed 停在**上一道**题上 —— 卡面纹丝不动而 1-4 还照样响应,
    // 每按一次就给上一道重复记一次复习。所以先落下 revealed, 失败就把题号放回队头 + 走收尾屏说明白。
    async next() {
      this.note = ''
      this.failMsg = ''
      this.editing = false
      this.amsg = ''
      this.revealed = false
      const id = this.queue.shift()
      if (id === undefined) { this.d = null; return }
      let d: any = null
      this.loading = true
      try {
        d = await api(`/api/problems/${id}`)
      } catch (e) {
        console.error('[review] 拉题详情失败', id, e)
      } finally {
        this.loading = false
      }
      if (!d || d.id === undefined) {
        this.queue.unshift(id)
        this.d = null
        this.failMsg = `⚠ 拉 #${id} 的详情失败(服务没起? 看 console)<br>`
          + '<span class="hint">这道题还在队列里 —— 关掉重开就接着问它</span>'
        this.syncSession()
        return
      }
      this.d = d
      this.quiz = this.host.quiz(this.d)
      this.active = 0
      this.$nextTick(() => { const c = this.$refs.card as HTMLElement | undefined; if (c) c.scrollTop = 0 })
      this.syncSession()
    },

    // 换模式: 只重排**剩下**的题, 当前这道不动, done/total 也不重来
    setMode(m: QueueMode) {
      if (!RV_MODES.includes(m)) return
      this.mode = m
      try { localStorage.setItem('lgpu-rv-mode', m) } catch { /* 隐私模式 */ }
      const byId = new Map(this.host.rows().map((p) => [p.id, p]))
      this.queue = orderQueue(this.queue.map((id) => byId.get(id)).filter(Boolean), m, 'problems') as number[]
      this.syncSession()
    },

    pick(state: QuizState, i: number) {
      if (this.revealed) return
      const has = state.pick.includes(i)
      if (state.multi) state.pick = has ? state.pick.filter((x) => x !== i) : [...state.pick, i]
      else state.pick = has ? [] : [i]
    },
    optClass(state: QuizState, i: number) {
      const picked = state.pick.includes(i), right = state.correct.includes(i)
      if (!this.revealed) return { picked }
      return { done: true, right, wrong: picked && !right, missed: state.multi && right && !picked }
    },

    reveal() {
      if (!this.d || this.revealed || this.busy) return
      this.revealed = true
      // 写过的解法排前面(starter 空壳放最后) —— 揭晓时要对照的是自己写过的那版
      const sols = [...this.d.solutions].sort((a: any, b: any) => Number(b.written) - Number(a.written))
      this.items = [{ name: '📝 笔记', md: this.d.note || '_(还没写笔记)_' },
        ...sols.map((x: any) => ({ name: x.name, code: x.content }))]
      this.active = 0
    },

    // 就地改答案卡: 复习时脑子正热, 这时候压缩成一句话最准
    startEdit() {
      if (!this.revealed) return
      this.draft = this.d.answer || ''
      this.editing = true
      this.$nextTick(() => (this.$refs.aedit as HTMLElement | undefined)?.focus())
    },
    cancelEdit() { this.editing = false },
    async saveAnswer() {
      if (!this.editing) return
      const content = this.draft
      let r: any
      try {
        r = await postJSON(`/api/problems/${this.d.id}/answer`, { content }, 'PUT')
      } catch { r = null }
      if (!r || !r.ok) { this.amsg = '没存上(服务没起?)'; return }
      this.d.answer = content
      this.editing = false
      this.amsg = '已存 ✓'
      setTimeout(() => { this.amsg = '' }, 1500)
    },

    // 押到队尾: 不评分 / 不写 FSRS / 不算进度, 只把这道题挪到本次会话的最后再问一遍
    defer() {
      if (!this.d || this.busy) return
      if (!this.queue.length) {
        this.note = '⚠ 已经是本轮最后一道了 —— 队尾就在这儿'
        return
      }
      this.queue.push(this.d.id)
      this.deferred.push(this.d.id)
      this.next()
    },

    // 暂停当前这道: 不评分, 从本轮队列里整个拿掉, 以后也不再进队列, 直到在详情页 / ⏸ 里恢复
    async pause() {
      if (!this.d || this.busy) return
      const id = this.d.id
      this.busy = true
      let ok = false
      try { ok = (await this.host.putMeta(id, { paused: true })).ok } catch { ok = false }
      if (!ok) {
        this.busy = false
        this.note = '⚠ 没暂停成功(服务没起?) —— 这道还在'
        return
      }
      const p = this.host.rows().find((x) => x.id === id)
      if (p && !p.paused) p.paused = new Date().toLocaleDateString('sv')
      this.queue = this.queue.filter((x) => x !== id)
      this.deferred = this.deferred.filter((x) => x !== id)
      this.total = this.done + this.queue.length
      try { this.host.refresh() } catch (e) { console.error('[review] 刷新看板失败', e) }
      try { await this.next() } finally { this.busy = false }
    },

    // busy 是**去重闸**: 一次评分要走 POST -> 刷看板 -> 再 GET 下一题, 这中间卡面还停在当前这道,
    // 手快按第二下就会给同一道题再记一次复习。服务端每条都照单全收, 只能前端拦。
    async rate(r: number) {
      if (!this.revealed || this.busy) return
      const id = this.d.id
      this.busy = true
      let res: any
      try {
        res = await postJSON(`/api/review/${id}`, { rating: r })
      } catch { res = null }
      if (!res || !res.ok) {
        this.busy = false
        this.note = '⚠ 没记录下来(服务没起?) —— 这道还在, 再按一次'
        return
      }
      const p = this.host.rows().find((x) => x.id === id)
      if (p) {
        p.due = res.card.due; p.reps = res.card.reps; p.stability = res.card.stability
        p.last_review = res.card.last_review; p.fsrs_state = res.card.state
        p.fsrs = res.card
      }
      if (r === 1) { this.queue.push(id); this.total++ }   // 忘了 -> 本次会话末尾再问一遍
      this.host.reviewsChanged()
      this.done++
      try { this.host.refresh() } catch (e) { console.error('[review] 刷新看板失败', e) }
      try { await this.next() } finally { this.busy = false }
    },

    // 键盘由 app.js 末尾那个全局 handler 转进来 —— 保持和其它 overlay 同一套分发顺序
    onKey(e: KeyboardEvent): boolean {
      if (this.editing && (e.ctrlKey || e.metaKey) && e.key === 's') { this.saveAnswer(); return true }
      if (e.ctrlKey || e.metaKey || e.altKey || e.isComposing || e.keyCode === 229) return false
      if (/^(INPUT|TEXTAREA|SELECT)$/.test((e.target as HTMLElement).tagName)) return false
      if (e.key === ' ') {
        if (!this.revealed) this.reveal()
        // 揭晓后不响应空格: 必须按 1-4, 防止手滑跳过一道没评分
        return true
      }
      if (e.key === '0') { this.defer(); return true }
      if (this.revealed && '1234'.includes(e.key)) { this.rate(+e.key); return true }
      return false
    },
    onEsc() {
      if (this.editing) this.cancelEdit()
      else this.close()
    },
  },
})
</script>

<template>
  <div class="overlay" :class="{ hidden: !open }" @click.self="close">
    <div class="detail review-detail">
      <div class="detail-head">
        <div>
          <span class="pill" v-text="d ? '#' + d.id : ''"></span>
          <span class="d-title" v-text="d ? d.title : ''"></span>
          <span class="hint" v-text="note || metaLine"></span>
        </div>
        <div class="rv-head-right">
          <div class="groupby rv-mode" title="只改队列顺序, 不改范围(到期的 + 还没进过复习的)">
            <button v-for="m in MODES" :key="m.k" class="gb-btn" :class="{ on: mode === m.k }"
                    @click="setMode(m.k)" v-text="m.label"></button>
          </div>
          <span class="rv-verdict" :class="verdict.cls" v-text="verdict.text"></span>
          <span class="hint" v-text="d ? (done + 1) + ' / ' + total : ''"></span>
          <button class="icon-btn" @click="close">✕</button>
        </div>
      </div>

      <div v-if="showEmpty" class="rv-empty">
        <span v-html="emptyMsg"></span>
        <br><button class="ghost rv-stats" @click="toStats">📈 看看复习进度</button>
      </div>

      <template v-else-if="d">
        <div class="rv-card" ref="card">
          <div>
            <div class="rv-ask">心里过一遍 <b>怎么切分 · 每个 program / 线程干什么 · 坑在哪</b>, 不写代码</div>
            <div class="lc-desc" v-html="descHtml"></div>
            <div v-if="hasQuiz" class="rv-quiz">
              <div class="rv-q" v-for="b in quizBlocks" :key="b.key">
                <div class="rv-q-label" v-text="b.label"></div>
                <div class="rv-opts">
                  <span v-if="!b.state" class="rv-q-hint">(这题还没写选项)</span>
                  <template v-else>
                    <button v-for="(t, i) in b.state.opts" :key="i"
                            class="rv-opt" :class="optClass(b.state, i)" @click="pick(b.state, i)">
                      <span class="k" v-text="KEYS[i]"></span><span v-text="t"></span>
                    </button>
                  </template>
                </div>
              </div>
            </div>
          </div>

          <!-- 答案卡: 标签 + 一句话思路 + 坑。note / 解法退成次要 tab -->
          <div v-if="revealed" id="rv-answer">
            <div class="rv-acard">
              <div class="rv-acard-head">
                <span class="rv-tagline" v-html="tagline"></span>
                <span class="rv-aedit" title="双击那段答案也能编辑"
                      @click="editing ? cancelEdit() : startEdit()"
                      v-text="editing ? 'Ctrl+S 保存 · Esc 取消' : '改一下'"></span>
                <span class="msg" v-text="amsg"></span>
              </div>
              <div v-show="!editing" class="rv-idea" title="双击编辑" @dblclick="startEdit" v-html="ideaHtml"></div>
              <div v-if="d.pit" class="rv-pit"><b>坑</b><span v-text="d.pit"></span></div>
              <textarea v-show="editing" id="rv-aedit-box" ref="aedit" v-model="draft"
                        spellcheck="false" placeholder="一句话思路… Ctrl+S 保存，Esc 取消"></textarea>
            </div>
            <div class="tabs">
              <button v-for="(x, k) in items" :key="k" class="tab" :class="{ on: active === k }"
                      @click="active = k" v-text="x.name"></button>
            </div>
            <div class="rv-body" v-html="bodyHtml"></div>
          </div>
        </div>

        <div class="rv-foot">
          <button v-if="!revealed" class="rv-reveal" @click="reveal">显示答案 <em>空格</em></button>
          <div v-else class="rv-rate">
            <button v-for="r in [1, 2, 3, 4]" :key="r" class="rv-btn" :data-r="r" @click="rate(r)">
              <b v-text="RATE[r][0]"></b>
              <i v-text="fmtInterval(preview[r] || 0)"></i>
              <u v-text="r + ' · ' + RATE[r][1]"></u>
            </button>
          </div>
          <button class="ghost rv-defer" :class="{ off: !queue.length }" @click="defer"
                  title="不评分 · 不写 FSRS —— 只把当前这张挪到本次会话的最后再问一遍">↓ 押到队尾 <em>0</em></button>
          <button class="ghost rv-pause" @click="pause"
                  title="这阵子都别问: 不评分, 以后不进复习队列, interval 一起冻住 —— 在详情页 / ⏸ 里恢复">⏸ 暂停</button>
        </div>
      </template>
    </div>
  </div>
</template>
