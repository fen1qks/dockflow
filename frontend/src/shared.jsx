import { useEffect, useRef, useState } from 'react'
import { Chart, registerables } from 'chart.js'

Chart.register(...registerables)
Chart.defaults.font.family = 'system-ui, -apple-system, "Segoe UI", Roboto, sans-serif'
Chart.defaults.color = '#5a6571'

const TIMEZONE = 'Europe/Warsaw'
const format = (options) => new Intl.DateTimeFormat('en-GB', { timeZone: TIMEZONE, ...options })
const timeFormat = format({ hour: '2-digit', minute: '2-digit' })
const dayFormat = format({ weekday: 'short', day: '2-digit', month: '2-digit', year: 'numeric' })
const shortFormat = format({ day: '2-digit', month: '2-digit' })

export const formatTime = (t) => (t ? timeFormat.format(new Date(t)) : '–')
export const formatDay = (t) => (t ? dayFormat.format(new Date(t)) : '–')
export const formatShort = (t) => (t ? `${shortFormat.format(new Date(t))} ${formatTime(t)}` : '–')
export const dateParts = (t) => format({ year: 'numeric', month: '2-digit', day: '2-digit' })
  .formatToParts(new Date(t)).reduce((o, p) => ({ ...o, [p.type]: p.value }), {})
export const toIsoDate = (t) => { const p = dateParts(t); return `${p.year}-${p.month}-${p.day}` }
export const minutesBetween = (a, b) => Math.round((new Date(b) - new Date(a)) / 60000)
export const formatMonth = (m) => new Date(`${String(m).slice(0, 7)}-15`).toLocaleDateString('en-GB', { month: 'long', year: 'numeric' })

export function fromWarsaw(date, time) {
  const approx = new Date(`${date}T${time}:00Z`)
  const offset = format({ timeZoneName: 'longOffset' }).formatToParts(approx).find((p) => p.type === 'timeZoneName').value
  return `${date}T${time}:00${offset.replace('GMT', '') || '+00:00'}`
}

export const DIRECTIONS = { unloading: 'Unloading', loading: 'Loading' }
export const STATUSES = {
  planned: ['Planned', 'gray'], at_gate: ['Go to dock', 'blue'], in_yard: ['In the yard', 'yellow'],
  waiting_list: ['Waiting list', 'red'], at_dock: ['Docked', 'blue'], in_progress: ['In progress', 'green'],
  finished: ['Finished', 'green'], exit: ['Left', 'gray'], no_show: ['No-show', 'red'],
  rejected: ['Rejected', 'red'], cancelled: ['Cancelled', 'gray'],
}
export const REASONS = {
  no_forklift: 'No free forklift', documents: 'Waiting for documents', forklift_breakdown: 'Forklift breakdown', no_space: 'No space in buffer',
}
export const PENALTIES = { no_show: 'No-show', late: 'Late, not reported' }

export const Status = ({ s }) => <span className={`badge ${STATUSES[s]?.[1] || 'gray'}`}>{STATUSES[s]?.[0] || s}</span>
export const ErrorMessage = ({ children }) => (children ? <div className="error" role="alert">{children}</div> : null)
export const SuccessMessage = ({ children }) => (children ? <div className="success" role="status">{children}</div> : null)
export const Empty = ({ children }) => <div className="empty">{children}</div>
export const ProgressBar = ({ percent, color }) => (
  <div className="progress"><i style={{ width: `${Math.min(100, Math.max(0, percent))}%` }} className={color} /></div>
)

export function Page({ title, toolbar, children }) {
  return (
    <>
      <div className="heading"><h1>{title}</h1><div className="toolbar">{toolbar}</div></div>
      {children}
    </>
  )
}

export function Card({ title, extraClass = '', children, toolbar }) {
  return (
    <section className={`card ${extraClass}`}>
      {title && <div className="card-top"><h2>{title}</h2>{toolbar}</div>}
      {children}
    </section>
  )
}

export function Table({ columns, rows, empty = 'Nothing here yet', rowKey = 'id', onRowClick }) {
  if (!rows) return <Empty>Loading…</Empty>
  if (!rows.length) return <Empty>{empty}</Empty>
  return (
    <div className="scroll">
      <table>
        <thead><tr>{columns.map((k) => <th key={k[0]} className={k[2]}>{k[0]}</th>)}</tr></thead>
        <tbody>
          {rows.map((w, i) => (
            <tr key={w[rowKey] ?? i} className={onRowClick ? 'clickable' : ''} onClick={onRowClick ? () => onRowClick(w) : undefined}>
              {columns.map((k) => <td key={k[0]} className={k[2]}>{k[1](w)}</td>)}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

export function Dialog({ title, onClose, children }) {
  useEffect(() => {
    const f = (e) => e.key === 'Escape' && onClose()
    window.addEventListener('keydown', f)
    return () => window.removeEventListener('keydown', f)
  }, [onClose])
  return (
    <div className="overlay" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="dialog" role="dialog" aria-label={title}>
        <div className="card-top"><h2>{title}</h2><button className="small" onClick={onClose}>Close</button></div>
        {children}
      </div>
    </div>
  )
}

export function ChartView({ kind = 'bar', data, options, height = 240, label }) {
  const ref = useRef()
  useEffect(() => {
    const w = new Chart(ref.current, {
      type: kind, data,
      options: { responsive: true, maintainAspectRatio: false, animation: false, plugins: { legend: { display: false } }, ...options },
    })
    return () => w.destroy()
  }, [kind, JSON.stringify(data)])
  return <div style={{ height }}><canvas ref={ref} role="img" aria-label={label} /></div>
}

export function useAction() {
  const [state, setState] = useState({ busy: false, error: null, ok: null })
  const run = async (f, ok) => {
    setState({ busy: true, error: null, ok: null })
    try {
      const w = await f()
      setState({ busy: false, error: null, ok: typeof ok === 'function' ? ok(w) : ok })
      return w
    } catch (e) {
      setState({ busy: false, error: e.message, ok: null })
      return undefined
    }
  }
  return { ...state, run, clear: () => setState({ busy: false, error: null, ok: null }) }
}

export function MonthSelect({ list, value, change }) {
  return (
    <select aria-label="Month" value={value || list?.[0] || ''} onChange={(e) => change(e.target.value)}>
      {(list || []).map((m) => <option key={m} value={m}>{formatMonth(m)}</option>)}
    </select>
  )
}
