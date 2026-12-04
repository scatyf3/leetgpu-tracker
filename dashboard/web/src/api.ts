// 所有请求都走绝对路径 /api/..., 本地 server.py 伺候
// eslint-disable-next-line @typescript-eslint/no-explicit-any
export const api = <T = any>(u: string, opt?: RequestInit): Promise<T> => fetch(u, opt).then((r) => r.json())

// 写请求一律带 JSON 头: server.py 只放行本机页面发来的 JSON 请求(挡跨站), 不带头的会被 403
// eslint-disable-next-line @typescript-eslint/no-explicit-any
export const postJSON = <T = any>(u: string, body: unknown, method = 'POST') =>
  api<T>(u, { method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
