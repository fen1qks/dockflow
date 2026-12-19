import { useCallback, useEffect, useRef, useState } from 'react'

let token = null
let logout = () => {}

export const onLogout = (f) => { logout = f }
export const setToken = (t) => { token = t }

async function send(method, url, data) {
  const headers = token ? { Authorization: `Bearer ${token}` } : {}
  let content
  if (data instanceof FormData) content = data
  else if (data !== undefined) {
    content = JSON.stringify(data)
    headers['Content-Type'] = 'application/json'
  }
  return fetch(url, { method, headers, body: content, credentials: 'same-origin' })
}

export async function refresh() {
  const r = await send('POST', '/api/auth/refresh/')
  const d = await r.json().catch(() => null)
  if (!r.ok) return null
  token = d.access
  return d.user
}

function describeError(d, status) {
  if (d && d.detail) return d.detail
  if (d && typeof d === 'object') {
    const first = Object.entries(d)[0]
    if (first) return `${first[0]}: ${[].concat(first[1]).map((x) => (typeof x === 'string' ? x : JSON.stringify(x))).join(' ')}`
  }
  return `Request failed (${status})`
}

export async function api(method, url, data, options = {}) {
  let r = await send(method, url, data)
  if (r.status === 401 && token && !url.startsWith('/api/auth/login')) {
    if (await refresh()) r = await send(method, url, data)
    else { token = null; logout(); throw new Error('Session expired') }
  }
  if (options.file && r.ok) return r.blob()
  const d = r.status === 204 ? null : await r.json().catch(() => null)
  if (!r.ok) {
    const e = new Error(describeError(d, r.status))
    e.data = d
    throw e
  }
  return d
}

export async function download(url, name) {
  const blob = await api('GET', url, undefined, { file: true })
  const a = document.createElement('a')
  a.href = URL.createObjectURL(blob)
  a.download = name
  a.click()
  setTimeout(() => URL.revokeObjectURL(a.href), 5000)
}

export function useData(url, every = 0) {
  const [state, setState] = useState({ data: null, error: null })
  const latest = useRef(url)
  latest.current = url
  const reload = useCallback(async () => {
    if (!url) return
    try {
      const data = await api('GET', url)
      if (latest.current === url) setState({ data, error: null })
    } catch (e) {
      if (latest.current === url) setState((s) => ({ ...s, error: e.message }))
    }
  }, [url])
  useEffect(() => {
    reload()
    const listener = () => reload()
    window.addEventListener('dockflow:refresh', listener)
    const id = every ? setInterval(reload, every * 1000) : null
    return () => { window.removeEventListener('dockflow:refresh', listener); if (id) clearInterval(id) }
  }, [reload, every])
  return { ...state, reload }
}
