import { useEffect, useState } from 'react'
import { api, useData } from '../api.js'
import {
  ErrorMessage, SuccessMessage, Card, Dialog, REASONS, ProgressBar, Empty, Status, Page, Table, formatDay, formatTime, minutesBetween, useAction,
} from '../shared.jsx'

function dockState(r) {
  const t = r.truck
  if (!r.active) return ['CLOSED', 'gray']
  if (!t) return ['FREE', 'gray']
  if (t.status === 'finished') return ['LEAVING', 'gray']
  if (t.percent > 130) return ['OVERRUN', 'red']
  if (t.status === 'at_dock') return ['DOCKED', 'blue']
  return [t.direction === 'loading' ? 'LOADING' : 'UNLOADING', 'green']
}

function DockChange({ a, docks, onClose }) {
  const [target, setTarget] = useState('')
  const action = useAction()
  const change = (dock) => action.run(async () => {
    const w = await api('POST', `/api/bookings/${a.id}/dock/`, { dock })
    window.dispatchEvent(new Event('dockflow:refresh'))
    return w
  }, (w) => `Assigned to dock ${w.dock}, ${formatTime(w.start)}–${formatTime(w.end)}`)
  return (
    <Dialog title={`${a.plate} · ${a.carrier}`} onClose={onClose}>
      <p>{a.number} · <Status s={a.status} /> · slot {formatTime(a.start)} · needs {a.needs} min</p>
      <div className="row">
        <label>Dock
          <select value={target} onChange={(e) => setTarget(e.target.value)}>
            <option value="">Choose…</option>
            {docks.map((r) => <option key={r.id} value={r.id}>{r.number}{r.cold ? ' (cold)' : ''}{r.truck ? ' · occupied' : r.next ? ` · free until ${formatTime(r.next)}` : ' · free'}</option>)}
          </select>
        </label>
      </div>
      <ErrorMessage>{action.error}</ErrorMessage><SuccessMessage>{action.ok}</SuccessMessage>
      <div className="actions">
        <button disabled={action.busy} onClick={() => change(null)}>Assign automatically</button>
        <button className="primary" disabled={!target || action.busy} onClick={() => change(Number(target))}>Assign dock</button>
      </div>
    </Dialog>
  )
}

const WaitingTruck = ({ p, now, select }) => (
  <button className={`waiting ${p.status === 'waiting_list' ? 'urgent' : ''}`} onClick={() => select(p)}>
    <b>{p.plate} ({p.country})</b>
    <span>{p.status === 'waiting_list' ? `late ${Math.max(0, minutesBetween(p.start, p.arrived))} min · needs ${p.needs} min`
      : p.status === 'in_yard' ? `early · own slot ${formatTime(p.start)}` : `go to dock ${p.dock}`}</span>
    <span>waiting {minutesBetween(p.arrived, now)} min</span>
  </button>
)

export function Yard({ view = 'yard' }) {
  const { data, error } = useData('/api/yard/', 5)
  const [selected, select] = useState(null)
  if (!data) return error ? <ErrorMessage>{error}</ErrorMessage> : <Empty>Loading…</Empty>
  const order = ['waiting_list', 'in_yard', 'at_gate']
  const inYard = [...data.yard].sort((a, b) => order.indexOf(a.status) - order.indexOf(b.status))
  const dialog = selected && <DockChange a={selected} docks={data.docks} onClose={() => select(null)} />
  if (view === 'list') {
    return (
      <Page title="Waiting list">
        <Card>
          <Table rows={inYard} onRowClick={select} empty="Nobody is waiting" columns={[
            ['Truck', (p) => <b>{p.plate}</b>], ['Carrier', (p) => `${p.carrier} (${p.country})`], ['Status', (p) => <Status s={p.status} />],
            ['Arrived', (p) => formatTime(p.arrived)], ['Waiting', (p) => `${minutesBetween(p.arrived, data.now)} min`], ['Own slot', (p) => formatTime(p.start)],
            ['Needs', (p) => `${p.needs} min`], ['Delay reported', (p) => (p.delayed ? 'yes' : 'no')],
          ]} />
        </Card>
        {dialog}
      </Page>
    )
  }
  if (view === 'alerts') return <Page title="Alerts"><Card><Alerts list={data.alerts} /></Card></Page>
  return (
    <Page title={`Yard & docks · ${formatDay(data.now)}, ${formatTime(data.now)}`} toolbar={(
      <div className="counters">
        <span><b>{data.today.total}</b> today</span><span><b>{data.today.done}</b> done</span>
        <span><b>{data.today.expected}</b> expected</span><span><b>{data.today.no_show}</b> no-show</span>
      </div>
    )}>
      <div className="yard">
        <div className="docks">
          {data.docks.map((r) => {
            const [label, color] = dockState(r)
            return (
              <article key={r.id} className={`dock ${color}`}>
                <h2>{r.number}{r.cold && <small> cold</small>}</h2>
                <strong>{label}</strong>
                {r.truck ? (
                  <>
                    <p>{r.truck.plate} · Team {r.truck.team}</p>
                    <ProgressBar percent={r.truck.percent} color={color} />
                    <p className="note">{r.truck.percent}% of plan</p>
                  </>
                ) : <p>{r.next ? `next ${formatTime(r.next)}` : 'no more bookings'}</p>}
              </article>
            )
          })}
        </div>
        <aside>
          <Card title="Waiting list">
            {inYard.map((p) => <WaitingTruck key={p.id} p={p} now={data.now} select={select} />)}
            {!inYard.length && <Empty>Nobody is waiting</Empty>}
            <p className="note">auto-assigned when a gap appears</p>
          </Card>
          <Card title="Alerts"><Alerts list={data.alerts.slice(0, 6)} /></Card>
        </aside>
      </div>
      {dialog}
    </Page>
  )
}

const Alerts = ({ list }) => (list.length ? (
  <ul className="alerts">{list.map((a, i) => <li key={i} className={a.level}><span>{a.text}</span><time>{formatTime(a.time)}</time></li>)}</ul>
) : <Empty>No alerts</Empty>)

export function Gate() {
  const { data, reload } = useData('/api/gate/', 5)
  const [plate, setPlate] = useState('')
  const [result, setResult] = useState(null)
  const action = useAction()
  const save = async (plate, type) => {
    const w = await action.run(() => api('POST', '/api/gate/', { plate, type }))
    if (w) { setResult({ ...w, type }); setPlate(''); reload() }
  }
  const searched = plate.replace(/\s/g, '').toUpperCase()
  const list = (data?.expected || []).filter((e) => !searched || e.plate.replace(/\s/g, '').includes(searched))
  const b = result?.booking
  return (
    <Page title="Gate">
      <div className="two-columns wide-left">
        <Card title="Expected today">
          <div className="row gate">
            <input type="search" aria-label="Plate" placeholder="Plate number" value={plate} onChange={(e) => setPlate(e.target.value.toUpperCase())} />
            <button className="primary" disabled={plate.trim().length < 4 || action.busy} onClick={() => save(plate, 'entry')}>Confirm entry</button>
          </div>
          <ErrorMessage>{action.error}</ErrorMessage>
          {result && (
            <div className={`result ${b ? (b.status === 'waiting_list' ? 'yellow' : 'green') : 'red'}`} role="status">
              {!b ? <><b>{result.plate}: no booking found</b><span>The dispatcher has been alerted.</span></>
                : result.type === 'exit' ? <b>{result.plate}: exit registered</b>
                  : b.status === 'at_gate' ? <><b>{result.plate} → dock {b.dock}</b><span>{formatTime(b.start)}–{formatTime(b.end)}</span></>
                    : b.status === 'in_yard' ? <><b>{result.plate}: wait in the yard</b><span>own slot {formatTime(b.start)}, dock {b.dock}</span></>
                      : <><b>{result.plate}: waiting list</b><span>all docks are busy</span></>}
            </div>
          )}
          <Table rows={list} empty="No trucks expected" columns={[
            ['Slot', (e) => <b>{formatTime(e.start)}</b>], ['Plate', (e) => e.plate], ['Carrier', (e) => `${e.carrier} (${e.country})`], ['Dock', (e) => e.dock],
            ['', (e) => (e.status === 'finished' ? <button className="small" onClick={() => save(e.plate, 'exit')}>Exit</button>
              : <button className="small" onClick={() => save(e.plate, 'entry')}>Entry</button>), 'right'],
          ]} />
        </Card>
        <Card title="Camera readings">
          <ul className="readings">
            {(data?.events || []).map((e) => (
              <li key={e.id} className={e.number ? '' : 'unknown'}>
                <time>{formatTime(e.time)}</time><b>{e.plate}</b><span>{e.type === 'entry' ? 'in' : 'out'}</span>
                <span>{e.number ? `${Math.round(e.confidence * 100)}%` : 'unknown'}</span>
              </li>
            ))}
          </ul>
        </Card>
      </div>
    </Page>
  )
}

const pad = (n) => String(Math.floor(n)).padStart(2, '0')

export function Tablet({ dictionaries }) {
  const [dock, setDock] = useState(() => localStorage.getItem('dock') || 'R1')
  const { data, reload } = useData(`/api/tablet/?dock=${dock}`, 5)
  const [pallets, setPallets] = useState(null)
  const [damages, setDamages] = useState(0)
  const a = useAction()
  const b = data?.current
  useEffect(() => { setPallets(b ? Number(b.pallets) : null); setDamages(0) }, [b?.id])
  const action = async (f, ok) => { await a.run(f, ok); reload() }
  const seconds = b?.started && !b.finished ? (new Date(data.now) - new Date(b.started)) / 1000 : 0
  const percent = b?.docked ? Math.round((100 * minutesBetween(b.docked, data.now)) / b.minutes) : 0
  return (
    <div className="tablet">
      <div className="heading">
        <h1>Dock {dock} <small>{data?.dock.team ? `Team ${data.dock.team} · shift ${data.shift} (${data.shift === 1 ? '06:00–14:00' : '14:00–22:00'})` : ''}</small></h1>
        <label className="inline">Dock
          <select value={dock} onChange={(e) => { localStorage.setItem('dock', e.target.value); setDock(e.target.value); a.clear() }}>
            {dictionaries.docks.map((r) => <option key={r.id}>{r.number}</option>)}
          </select>
        </label>
      </div>
      <ErrorMessage>{a.error}</ErrorMessage><SuccessMessage>{a.ok}</SuccessMessage>
      {b ? (
        <>
          <div className="two-columns">
            <Card>
              <span className="note">Current truck</span>
              <p className="plate">{b.plate}</p>
              <dl className="details">
                <dt>Booking</dt><dd>{b.number}</dd><dt>Carrier</dt><dd>{b.carrier} ({b.country})</dd>
                <dt>Cargo</dt><dd>{b.cargo}</dd><dt>Planned</dt><dd>{b.minutes} min</dd><dt>Docked</dt><dd>{formatTime(b.docked)}</dd>
              </dl>
            </Card>
            <Card>
              <span className="note">Operation time</span>
              <p className="stopwatch">{pad(seconds / 3600)}:{pad((seconds / 60) % 60)}:{pad(seconds % 60)}</p>
              <ProgressBar percent={percent} color={percent > 130 ? 'red' : percent > 100 ? 'yellow' : 'green'} />
              <p className="note">{percent}% of planned time at the dock</p>
            </Card>
          </div>
          <div className="two-columns buttons">
            <button className="start" disabled={!!b.started || a.busy} onClick={() => action(() => api('POST', '/api/operations/', { booking: b.id }))}>START</button>
            <button className="stop" disabled={!b.started || a.busy} onClick={() => action(() => api('PATCH', `/api/operations/${b.operation}/`, { pallets, damages }), (w) => `${b.plate} finished in ${w.minutes} min`)}>STOP</button>
          </div>
          <div className="three-columns">
            <Card title="Pallets handled"><Counter n={pallets ?? 0} change={setPallets} /></Card>
            <Card title="Damages"><Counter n={damages} change={setDamages} /></Card>
            <Card title="Report downtime">
              {dictionaries.reasons.map((r) => (
                <button key={r.code} className="reason" disabled={!b.started || a.busy} onClick={() => action(() => api('POST', `/api/operations/${b.operation}/downtime/`, { reason: r.code, minutes: 5 }), `Saved: ${REASONS[r.code]}, 5 min`)}>{REASONS[r.code]}</button>
              ))}
              {!!b.downtimes?.length && <p className="note">{b.downtimes.length} reported</p>}
            </Card>
          </div>
        </>
      ) : data && <Card><Empty>The dock is free.</Empty></Card>}
      {!!data?.next.length && (
        <Card title="Next at this dock">
          <Table rowKey="number" rows={data.next} columns={[['Slot', (n) => <b>{formatTime(n.start)}</b>], ['Truck', (n) => n.plate], ['Booking', (n) => n.number], ['Status', (n) => <Status s={n.status} />]]} />
        </Card>
      )}
    </div>
  )
}

const Counter = ({ n, change }) => (
  <div className="counter">
    <button aria-label="Less" onClick={() => change(Math.max(0, n - 1))}>−</button><b>{n}</b>
    <button aria-label="More" onClick={() => change(Math.min(66, n + 1))}>+</button>
  </div>
)
