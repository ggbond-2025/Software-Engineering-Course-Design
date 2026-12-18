export type Session = { username: string; houseId: string | null }
type Credentials = { username: string; password: string }

export async function sessionRequest(
  action: 'login' | 'register' | 'logout' | 'session',
  credentials?: Credentials,
): Promise<Session | null> {
  const response = await fetch('/api/' + action, {
    method: action === 'session' ? 'GET' : 'POST',
    headers: credentials && { 'Content-Type': 'application/json' },
    body: JSON.stringify(credentials),
    signal: AbortSignal.timeout(10000),
  }).catch(() => { throw new Error('无法连接账号服务，请稍后重试') })
  if (response.status === 204 || (action === 'session' && response.status === 401)) return null
  const result = await response.json().catch(() => null)
  if (!response.ok || !result?.username) throw new Error(result?.message || '账号服务暂时不可用')
  return result
}
