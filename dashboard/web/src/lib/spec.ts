import katex from 'katex'

// ---- LeetGPU 题面(problem.html)里的公式 ------------------------------------
// spec 是现成的 HTML, 公式用 MathJax 那套分隔符: 行内 \( … \), 独立成块 \[ … \]。
// 这里在字符串上把它们换成 KaTeX 的输出, 不依赖 DOM —— 详情页、解题模式、复习面板都走这一个函数。
//
// 注意 align 环境里的换行写法 `\\[1em]`: 那是「\\ 换行 + [1em] 行距」, 不是公式开头。
// 所以开头的 \[ 前面不能紧跟另一个反斜杠(后行断言)。
const MATH = /(?<!\\)\\\[([\s\S]+?)\\\]|(?<!\\)\\\(([\s\S]+?)\\\)/g

const ENT: Record<string, string> = { '&amp;': '&', '&lt;': '<', '&gt;': '>', '&quot;': '"', '&#39;': "'", '&nbsp;': ' ' }
// 公式在 HTML 里, & < > 可能被转义过(align 的 & 尤其常见), 交给 KaTeX 前先还原
const decode = (s: string) => s.replace(/&(amp|lt|gt|quot|#39|nbsp);/g, (m) => ENT[m])

export function renderSpec(html: string): string {
  if (!html) return ''
  return html.replace(MATH, (_, block: string | undefined, inline: string | undefined) =>
    katex.renderToString(decode((block ?? inline) as string).trim(), {
      displayMode: block !== undefined,
      throwOnError: false,
    }))
}
