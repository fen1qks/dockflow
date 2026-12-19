import { useState } from 'react'
import { api, download, useData } from '../api.js'
import {
  ErrorMessage, SuccessMessage, DIRECTIONS, Card, MonthSelect, Empty, Page, Table, ChartView, formatShort, formatMonth, useAction,
} from '../shared.jsx'

const Tile = ({ label, value, note, bad }) => (
  <div className="tile"><span>{label}</span><b className={bad ? 'bad' : ''}>{value}</b><small>{note}</small></div>
)
const GRID = '#e6e9ed'
const axis = (title) => ({ title: { display: true, text: title }, grid: { color: GRID }, beginAtZero: true })

export function Dashboard() {
  const [m, setMonth] = useState('')
  const { data, error } = useData(`/api/reports/dashboard/${m && `?month=${m}`}`)
  if (!data) return error ? <ErrorMessage>{error}</ErrorMessage> : <Empty>Loading…</Empty>
  const k = data.kpi
  return (
    <Page title={`Dashboard · ${formatMonth(data.month)}`} toolbar={<MonthSelect list={data.months} value={String(data.month).slice(0, 7)} change={setMonth} />}>
      <div className="tiles">
        <Tile label="Avg. stay on site" value={`${k.stay} min`} note={`waiting ${k.waiting} · handling ${k.handling}`} />
        <Tile label="Trucks served" value={k.operations} note={`${k.bookings} bookings`} />
        <Tile label="No-show rate" value={`${k.no_show_rate}%`} note={`${k.no_show} bookings`} />
        <Tile label="Arrivals before 9:00" value={`${k.peak}%`} note="morning peak" />
      </div>
      <div className="two-columns">
        <Card title="Arrivals and waiting by hour">
          <ChartView label="Arrivals and waiting by hour" height={270} data={{
            labels: data.hours.map((h) => `${h.hour}:00`),
            datasets: [
              { label: 'Waiting [min]', type: 'line', data: data.hours.map((h) => h.waiting), borderColor: '#c2392b', backgroundColor: '#c2392b', yAxisID: 'y1', tension: 0.3, pointRadius: 2 },
              { label: 'Trucks per day', data: data.hours.map((h) => h.arrivals), backgroundColor: '#9fb0c2' },
            ],
          }} options={{ plugins: { legend: { display: true, position: 'bottom' } }, scales: { x: { grid: { display: false } }, y: axis('trucks'), y1: { ...axis('minutes'), position: 'right', grid: { display: false } } } }} />
        </Card>
        <Card title="Average stay by day">
          <ChartView label="Average stay by day" kind="line" height={270} data={{
            labels: data.days.map((d) => String(d.day).slice(8)),
            datasets: [{ data: data.days.map((d) => d.stay), borderColor: '#2f6db3', backgroundColor: '#2f6db322', fill: true, tension: 0.25, pointRadius: 2 }],
          }} options={{ scales: { x: { grid: { display: false } }, y: axis('minutes') } }} />
        </Card>
      </div>
    </Page>
  )
}

export function TeamChart({ teams, threshold, height = 290 }) {
  return (
    <>
      <div className="bars" style={{ height }} role="img" aria-label="Team efficiency coefficient">
        <div className="threshold" style={{ bottom: `calc(${(threshold / 1.6) * 100}% * 0.86 + 26px)` }}><span>threshold {threshold.toFixed(2)}</span></div>
        {teams.map((b) => (
          <div key={b.team} className="bar">
            <b>{Number(b.coefficient).toFixed(2)}</b>
            <i className={b.flagged ? 'red' : ''} style={{ height: `${(Math.min(1.6, b.coefficient) / 1.6) * 86}%` }} />
            <span>{b.team}</span>
          </div>
        ))}
      </div>
    </>
  )
}

export function Monthly() {
  const [m, setMonth] = useState('')
  const { data: d, error, reload } = useData(`/api/reports/monthly/${m && `?month=${m}`}`)
  const months = useData('/api/reports/dashboard/').data?.months
  const a = useAction()
  if (!d) return error ? <ErrorMessage>{error}</ErrorMessage> : <Empty>Loading…</Empty>
  const ym = String(d.month).slice(0, 7)
  const k = d.kpi
  return (
    <Page title={`Monthly report · ${formatMonth(d.month)}`} toolbar={(
      <>
        <MonthSelect list={months} value={ym} change={setMonth} />
        <button onClick={() => a.run(() => download(`/api/reports/monthly.pdf?month=${ym}`, `dockflow-${ym}.pdf`))} disabled={a.busy}>Download PDF</button>
        <button className="primary" disabled={a.busy} onClick={async () => { await a.run(() => api('POST', '/api/reports/send/', { month: ym }), (w) => `Sent to ${w.recipients.join(', ')}`); reload() }}>Send by e-mail</button>
      </>
    )}>
      <ErrorMessage>{a.error}</ErrorMessage><SuccessMessage>{a.ok}</SuccessMessage>
      <div className="tiles">
        <Tile label="Avg. stay on site" value={`${k.stay} min`} note={`waiting ${k.waiting} · handling ${k.handling}`} />
        <Tile label="No-show rate" value={`${k.no_show_rate}%`} note={`${k.no_show} of ${k.bookings} bookings`} />
        <Tile label="Operations measured" value={k.operations} note="100% of served trucks" />
        <Tile label="Teams over threshold" value={d.findings.length} bad={d.findings.length > 0} note={`coefficient > ${d.threshold.toFixed(2)}`} />
      </div>
      <div className="two-columns">
        <Card title="Team efficiency coefficient"><TeamChart teams={d.teams} threshold={d.threshold} /></Card>
        {d.findings.map((w) => (
          <Card key={w.team} extraClass="problem" title={`Team ${w.team}: why ${w.slower}% slower?`}>
            <dl className="reasons">
              <div><dt>Preparation (dock → start)</dt><dd>{Math.round(w.preparation)} min</dd><small>other teams {Math.round(w.expected_preparation)} min</small></div>
              <div><dt>Handling per pallet</dt><dd>{w.per_pallet} min</dd><small>other teams {w.expected_per_pallet} min</small></div>
              <div><dt>Delays on afternoon shift</dt><dd>{w.afternoon_share}%</dd><small>of all late operations</small></div>
              <div><dt>Main downtime reason</dt><dd>{w.reason}</dd><small>{w.reason_share}% of reports</small></div>
            </dl>
            <p className="recommendation"><b>Recommendation:</b> {w.recommendation}</p>
          </Card>
        ))}
        {!d.findings.length && <Card><Empty>All teams are within the threshold.</Empty></Card>}
      </div>
      {!!d.sent?.length && <p className="note">Sent {formatShort(d.sent[0].sent)} to {d.sent[0].recipients}</p>}
    </Page>
  )
}

export function Teams({ statsOnly }) {
  const [m, setMonth] = useState('')
  const months = useData(statsOnly ? null : '/api/reports/dashboard/').data?.months
  const { data } = useData(statsOnly ? null : `/api/reports/teams/${m && `?month=${m}`}`)
  const stats = useData('/api/team-stats/').data
  const monthKeys = [...new Set((stats || []).map((s) => s.month))].sort()
  const teamNames = [...new Set((stats || []).map((s) => s.team))]
  const trend = teamNames.map((t) => ({ team: t, ...Object.fromEntries(stats.filter((s) => s.team === t).map((s) => [s.month, s.coefficient])) }))
  return (
    <Page title="Teams" toolbar={!statsOnly && <MonthSelect list={months} value={m} change={setMonth} />}>
      {!statsOnly && (
        <Card title="Results in the month">
          <Table rowKey="team" rows={data} columns={[
            ['Team', (b) => <b>{b.team}</b>], ['Operations', (b) => b.operations, 'numeric'],
            ['Coefficient', (b) => <b className={b.flagged ? 'bad' : ''}>{Number(b.coefficient).toFixed(2)}</b>, 'numeric'],
            ['Preparation', (b) => `${b.preparation} min`, 'numeric'], ['Min / pallet', (b) => b.per_pallet, 'numeric'],
            ['Afternoon share of delays', (b) => (b.afternoon_share == null ? '–' : `${b.afternoon_share}%`), 'numeric'],
            ['Main downtime reason', (b) => (b.reason ? `${b.reason} (${b.reason_share}%)` : '–')],
          ]} />
        </Card>
      )}
      <Card title="Coefficient by month">
        <Table rowKey="team" rows={stats ? trend : null} columns={[['Team', (t) => <b>{t.team}</b>],
          ...monthKeys.map((x) => [formatMonth(x), (t) => <span className={t[x] > 1.2 ? 'bad' : ''}>{t[x] ? Number(t[x]).toFixed(2) : '–'}</span>, 'numeric'])]} />
        <p className="note">1.00 means the expected time. Statistics are calculated per team, never per person.</p>
      </Card>
    </Page>
  )
}

export function Carriers() {
  const [m, setMonth] = useState('')
  const months = useData('/api/reports/dashboard/').data?.months
  const { data } = useData(`/api/reports/carriers/${m && `?month=${m}`}`)
  return (
    <Page title="Carriers" toolbar={<MonthSelect list={months} value={m} change={setMonth} />}>
      <Card>
        <Table rowKey="carrier" rows={data} columns={[
          ['Carrier', (c) => <b>{c.carrier}</b>], ['Country', (c) => c.country], ['Bookings', (c) => c.bookings, 'numeric'],
          ['No-show', (c) => <span className={c.no_show > 4 ? 'bad' : ''}>{c.no_show}</span>, 'numeric'],
          ['Late > 30 min', (c) => (c.late_share == null ? '–' : `${c.late_share}%`), 'numeric'], ['Avg. stay', (c) => `${c.stay ?? '–'} min`, 'numeric'],
        ]} />
      </Card>
    </Page>
  )
}

export function Model() {
  const { data, reload } = useData('/api/reports/model/')
  const a = useAction()
  return (
    <Page title="Time model" toolbar={<button className="primary" disabled={a.busy} onClick={async () => { await a.run(() => api('POST', '/api/reports/model/'), 'Model recalculated from the last 90 days'); reload() }}>Recalculate</button>}>
      <ErrorMessage>{a.error}</ErrorMessage><SuccessMessage>{a.ok}</SuccessMessage>
      <p className="formula">T = (documents + pallets × minutes per pallet) × team coefficient</p>
      <div className="two-columns">
        <Card title="Minutes per pallet">
          <Table rowKey="goods" rows={data?.goods} columns={[
            ['Goods', (g) => <b>{g.goods}</b>], ['Direction', (g) => DIRECTIONS[g.direction]],
            ['Before', (g) => g.initial, 'numeric'], ['Measured', (g) => <b>{g.per_pallet}</b>, 'numeric'], ['Samples', (g) => g.measurements, 'numeric'],
          ]} />
        </Card>
        <Card title="Document time by country">
          <ChartView label="Document time by country" height={280} data={{
            labels: (data?.documents || []).map((d) => d.country),
            datasets: [{ data: (data?.documents || []).map((d) => d.minutes), backgroundColor: (data?.documents || []).map((d) => (d.minutes > 15 ? '#c2392b' : '#9fb0c2')) }],
          }} options={{ scales: { x: { grid: { display: false } }, y: axis('minutes') } }} />
        </Card>
      </div>
    </Page>
  )
}

export function Export() {
  const [m, setMonth] = useState('')
  const months = useData('/api/reports/dashboard/').data?.months
  const a = useAction()
  const ym = m || months?.[0]
  return (
    <Page title="Export CSV">
      <Card>
        <p>One row per visit: slot, camera times, team, waiting, preparation, operation and stay.</p>
        <ErrorMessage>{a.error}</ErrorMessage>
        <div className="row left"><MonthSelect list={months} value={m} change={setMonth} />
          <button className="primary" disabled={!ym || a.busy} onClick={() => a.run(() => download(`/api/reports/export.csv?month=${ym}`, `dockflow-visits-${ym}.csv`))}>Download</button></div>
      </Card>
    </Page>
  )
}
