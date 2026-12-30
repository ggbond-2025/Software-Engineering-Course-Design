export type Session = {
  username: string
  houseId: string | null
  role: 'admin' | 'member' | null
  houses: { houseId: string; name: string }[]
}
export type ChangeSession = (session: Session | null) => void
export type Invitation = { id: string; name: string }

export async function request<T>(path: string, method = 'GET', data?: object, timeout = 10000): Promise<T> {
  const response = await fetch('/api/' + path, {
    method, headers: data && { 'Content-Type': 'application/json' },
    body: JSON.stringify(data), signal: AbortSignal.timeout(timeout),
  }).catch(() => { throw new Error('无法连接住宅服务，请检查后端是否已启动') })
  if (response.status === 401 && path !== 'login') {
    window.dispatchEvent(new Event('session-ended'))
    throw new Error('请重新登录')
  }
  if (response.status === 204) return null as T
  const result = await response.json().catch(() => null)
  if (!response.ok || !result) throw new Error(result?.message || '住宅服务暂时不可用')
  return result
}
