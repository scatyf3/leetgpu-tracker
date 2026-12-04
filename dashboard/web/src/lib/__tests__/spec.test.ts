import { describe, expect, it } from 'vitest'
import { renderSpec } from '../spec'

const katexCount = (html: string) => (html.match(/class="katex"/g) || []).length
const displayCount = (html: string) => (html.match(/class="katex-display"/g) || []).length

describe('renderSpec', () => {
  it('行内 \\( \\) 和独立 \\[ \\] 都换成 KaTeX', () => {
    const html = renderSpec('<p>size \\(N \\times d\\):</p>\\[ y = x^2 \\]')
    expect(katexCount(html)).toBe(2)
    expect(displayCount(html)).toBe(1)
    expect(html).not.toContain('\\(')
  })
  it('align 里的 \\\\[1em] 不是公式开头', () => {
    const src = '\\[\n\\begin{align*}\nN &= 2 \\\\[1em]\nQ &= 1\n\\end{align*}\n\\]'
    const html = renderSpec(src)
    expect(displayCount(html)).toBe(1)
    expect(html).not.toContain('katex-error')
  })
  it('公式里转义过的 &amp; 先还原再交给 KaTeX', () => {
    const html = renderSpec('\\[\\begin{align*} a &amp;= 1 \\end{align*}\\]')
    expect(html).not.toContain('katex-error')
    expect(displayCount(html)).toBe(1)
  })
  it('没有公式的 HTML 原样返回, 空串返回空串', () => {
    expect(renderSpec('<p>a &lt; b</p>')).toBe('<p>a &lt; b</p>')
    expect(renderSpec('')).toBe('')
  })
})
