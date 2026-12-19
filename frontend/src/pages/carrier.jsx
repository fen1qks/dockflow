import { useEffect, useState } from 'react'
import { api, useData } from '../api.js'
import {
  ErrorMessage, SuccessMessage, PENALTIES, DIRECTIONS, Card, Dialog, ProgressBar, Empty, Status, Page, Table, formatDay, formatTime, formatShort, toIsoDate, useAction, fromWarsaw,
} from '../shared.jsx'

export function Booking({ id, onClose }) {
  const { data } = useData(`/api/bookings/${id}/`)
  return (
    <Dialog title={data?.number || 'Booking'} onClose={onClose}>
      {!data ? <Empty>Loading…</Empty> : (
        <>
          <dl className="details">
            <dt>Status</dt><dd><Status s={data.status} /></dd>
            <dt>Slot</dt><dd>{formatDay(data.start)}, {formatTime(data.start)} · dock {data.dock} · {data.minutes} min</dd>
            <dt>Truck</dt><dd>{data.plate} · {data.driver}</dd>
            <dt>Carrier</dt><dd>{data.carrier} ({data.country})</dd>
            <dt>Cargo</dt><dd>{DIRECTIONS[data.direction]} · {data.cargo}</dd>
          </dl>
          <h3>History</h3>
          <ol className="history">
            {data.history.map((h, i) => <li key={i}><b>{formatShort(h.time)}</b> <Status s={h.status} /> <span>{h.user}</span></li>)}
          </ol>
        </>
      )}
    </Dialog>
  )
}

const COLUMNS = [
  ['Booking', (a) => <b>{a.number}</b>], ['Date', (a) => formatDay(a.start)], ['Slot', (a) => formatTime(a.start)], ['Dock', (a) => a.dock],
  ['Truck', (a) => a.plate], ['Cargo', (a) => a.cargo], ['Status', (a) => <Status s={a.status} />],
]

export function Bookings({ all, now }) {
  const [q, setQ] = useState('')
  const [date, setDate] = useState(all ? toIsoDate(now) : '')
  const [page, setPage] = useState(0)
  const [selected, select] = useState(null)
  const params = new URLSearchParams({ page, ...(q && { q }), ...(date && { date }) })
  const { data, error } = useData(`/api/bookings/?${params}`)
  const columns = all ? [...COLUMNS.slice(0, 5), ['Carrier', (a) => `${a.carrier} (${a.country})`], ...COLUMNS.slice(5)] : COLUMNS
  return (
    <Page title={all ? 'Bookings' : 'My bookings'} toolbar={(
      <>
        <input type="date" aria-label="Date" value={date} onChange={(e) => { setDate(e.target.value); setPage(0) }} />
        <input type="search" placeholder="Number, plate, carrier" value={q} onChange={(e) => { setQ(e.target.value); setPage(0) }} />
      </>
    )}>
      <ErrorMessage>{error}</ErrorMessage>
      <Card>
        <Table columns={columns} rows={data?.results} onRowClick={(a) => select(a.id)} empty="No bookings match these filters" />
        {data && data.count > 50 && (
          <div className="table-footer">
            <span>{page * 50 + 1}–{Math.min(data.count, page * 50 + 50)} of {data.count}</span>
            <button className="small" disabled={!page} onClick={() => setPage(page - 1)}>Previous</button>
            <button className="small" disabled={page * 50 + 50 >= data.count} onClick={() => setPage(page + 1)}>Next</button>
          </div>
        )}
      </Card>
      {selected && <Booking id={selected} onClose={() => select(null)} />}
    </Page>
  )
}

const tomorrow = (t) => { const d = new Date(new Date(t).getTime() + 86400000); return toIsoDate(d) }

export function BookingForm({ dictionaries, now }) {
  const vehicles = useData('/api/vehicles/').data
  const drivers = useData('/api/drivers/').data
  const [f, setForm] = useState({ date: tomorrow(now), direction: 'unloading', vehicle: '', driver: '', cargo: [{ goods: dictionaries.goods[0].id, pallet_type: 'EUR', pallets: 22 }] })
  const [slots, setSlots] = useState(null)
  const [slot, select] = useState(null)
  const [booked, setBooked] = useState(null)
  const [showFull, setShowFull] = useState(false)
  const search = useAction()
  const saving = useAction()
  const valid = f.cargo.every((c) => c.pallets >= 1 && c.pallets <= 66) && f.date
  const query = JSON.stringify([f.date, f.direction, f.cargo, booked?.id])

  useEffect(() => {
    if (vehicles?.length && !f.vehicle) setForm((s) => ({ ...s, vehicle: vehicles[0].id }))
    if (drivers?.length && !f.driver) setForm((s) => ({ ...s, driver: drivers[0].id }))
  }, [vehicles, drivers])

  useEffect(() => {
    if (!valid) return undefined
    const id = setTimeout(async () => {
      const w = await search.run(() => api('POST', '/api/slots/', { date: f.date, direction: f.direction, cargo: f.cargo }))
      setSlots(w || null)
      select(null)
    }, 250)
    return () => clearTimeout(id)
  }, [query])

  const cargo = (i, field, v) => setForm({ ...f, cargo: f.cargo.map((c, j) => (j === i ? { ...c, [field]: v } : c)) })
  const reserve = async () => {
    const w = await saving.run(() => api('POST', '/api/bookings/', { start: slot.start, direction: f.direction, cargo: f.cargo, vehicle: f.vehicle, driver: f.driver }))
    if (w) setBooked(w)
  }
  const available = (slots?.slots || []).map((o) => ({ ...o, ok: o.dock && o.booked < o.limit }))
  const visible = showFull ? available : available.filter((o) => o.ok)

  return (
    <div className="two-columns">
      <div>
        <h1>Book a time slot</h1>
        <Card>
          <label>Distribution centre<input value={dictionaries.centre.name} readOnly /></label>
          <div className="row">
            <label>Date<input type="date" value={f.date} min={toIsoDate(now)} onChange={(e) => setForm({ ...f, date: e.target.value })} /></label>
            <label>Direction
              <select value={f.direction} onChange={(e) => setForm({ ...f, direction: e.target.value })}>
                <option value="unloading">Unloading</option><option value="loading">Loading</option>
              </select>
            </label>
          </div>
          <div className="row">
            <label>Vehicle
              <select value={f.vehicle} onChange={(e) => setForm({ ...f, vehicle: Number(e.target.value) })}>
                {(vehicles || []).map((p) => <option key={p.id} value={p.id}>{p.plate}{p.cold ? ' (cold)' : ''}</option>)}
              </select>
            </label>
            <label>Driver
              <select value={f.driver} onChange={(e) => setForm({ ...f, driver: Number(e.target.value) })}>
                {(drivers || []).map((k) => <option key={k.id} value={k.id}>{k.name}</option>)}
              </select>
            </label>
          </div>
          <h3>Cargo</h3>
          {f.cargo.map((c, i) => (
            <div className="row cargo" key={i}>
              <label>Goods
                <select value={c.goods} onChange={(e) => cargo(i, 'goods', Number(e.target.value))}>
                  {dictionaries.goods.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
                </select>
              </label>
              <label>Pallet type
                <select value={c.pallet_type} onChange={(e) => cargo(i, 'pallet_type', e.target.value)}>
                  {dictionaries.pallet_types.map((t) => <option key={t.code}>{t.code}</option>)}
                </select>
              </label>
              <label>Pallets<input type="number" min="1" max="66" value={c.pallets} onChange={(e) => cargo(i, 'pallets', Number(e.target.value))} /></label>
              {f.cargo.length > 1 && <button className="small" aria-label="Remove cargo line" onClick={() => setForm({ ...f, cargo: f.cargo.filter((_, j) => j !== i) })}>✕</button>}
            </div>
          ))}
          <button className="link" onClick={() => setForm({ ...f, cargo: [...f.cargo, { goods: dictionaries.goods[0].id, pallet_type: 'EUR', pallets: 5 }] })}>+ Add another cargo line</button>
          {!valid && <ErrorMessage>Enter 1 to 66 pallets and a date</ErrorMessage>}
          {slots?.minutes && (
            <div className="estimate">
              <span>Estimated handling time</span>
              <b>{Number(slots.documents).toFixed(0)} min docs + {slots.lines.map((l) => `${l.pallets} × ${Number(l.per_pallet).toFixed(1)} min`).join(' + ')} = {Math.round(slots.total)} min</b>
              <b>→ {slots.minutes} min slot</b>
            </div>
          )}
          <p className="note">Slot length is calculated from measured handling times.</p>
        </Card>
      </div>
      <div>
        <div className="heading"><h1>Available slots</h1><label className="inline"><input type="checkbox" checked={showFull} onChange={(e) => setShowFull(e.target.checked)} /> show full hours</label></div>
        {booked ? (
          <Card extraClass="confirmed">
            <h2>Booked: {booked.number}</h2>
            <p className="large">{formatDay(booked.start)}, {formatTime(booked.start)}</p>
            <p>Dock {booked.dock} · {booked.minutes} min · {booked.plate}</p>
            <button onClick={() => { setBooked(null); select(null) }}>Book another slot</button>
          </Card>
        ) : (
          <Card>
            <ErrorMessage>{search.error || saving.error}</ErrorMessage>
            <div className="slots-heading"><span>Time</span><span>Dock</span><span>Length</span><span>Hour load</span></div>
            <div className="slots">
              {visible.map((o) => (
                <button key={o.start} className={`slot ${slot?.start === o.start ? 'selected' : ''}`} disabled={!o.ok} onClick={() => select(o)}>
                  <b>{formatTime(o.start)}</b><span>{o.dock || '–'}</span><span>{slots.minutes} min</span>
                  <span className="load"><ProgressBar percent={(100 * o.booked) / o.limit} color={o.ok ? (o.booked / o.limit > 0.8 ? 'yellow' : 'green') : 'red'} />{o.ok ? `${o.booked}/${o.limit}` : 'full'}</span>
                </button>
              ))}
              {slots && !visible.length && <Empty>No free slot on this day. Try another date.</Empty>}
            </div>
            <div className="actions"><button className="primary" disabled={!slot || saving.busy || !f.vehicle} onClick={reserve}>{slot ? `Book ${formatTime(slot.start)} · ${slot.dock}` : 'Choose a slot'}</button></div>
          </Card>
        )}
      </div>
    </div>
  )
}

function Records({ title, url, columns, fields, blank }) {
  const { data, reload } = useData(url)
  const [f, setForm] = useState(blank)
  const a = useAction()
  const add = async (e) => {
    e.preventDefault()
    if (await a.run(() => api('POST', url, f), 'Saved')) { setForm(blank); reload() }
  }
  return (
    <Page title={title}>
      <div className="two-columns wide-left">
        <Card><Table columns={columns} rows={data} /></Card>
        <Card title="Add new">
          <form onSubmit={add}>
            {fields(f, setForm)}
            <ErrorMessage>{a.error}</ErrorMessage><SuccessMessage>{a.ok}</SuccessMessage>
            <button className="primary" disabled={a.busy}>Add</button>
          </form>
        </Card>
      </div>
    </Page>
  )
}

export const Vehicles = () => (
  <Records title="Vehicles" url="/api/vehicles/" blank={{ plate: '', cold: false }}
    columns={[['Plate', (p) => <b>{p.plate}</b>], ['Type', (p) => (p.cold ? <span className="badge blue">Refrigerated</span> : 'Standard')]]}
    fields={(f, u) => (
      <>
        <label>Registration number<input required value={f.plate} onChange={(e) => u({ ...f, plate: e.target.value.toUpperCase() })} placeholder="DW 1AB23" /></label>
        <label className="inline"><input type="checkbox" checked={f.cold} onChange={(e) => u({ ...f, cold: e.target.checked })} /> Refrigerated</label>
      </>
    )} />
)

export const Drivers = () => (
  <Records title="Drivers" url="/api/drivers/" blank={{ name: '', phone: '' }}
    columns={[['Name', (k) => <b>{k.name}</b>], ['Phone', (k) => k.phone]]}
    fields={(f, u) => (
      <>
        <label>Full name<input required value={f.name} onChange={(e) => u({ ...f, name: e.target.value })} /></label>
        <label>Phone<input required value={f.phone} onChange={(e) => u({ ...f, phone: e.target.value })} placeholder="+48 600 000 000" /></label>
      </>
    )} />
)

export function ReportDelay({ a, onSaved }) {
  const start = new Date(new Date(a.start).getTime() + 2 * 3600000)
  const [date, setDate] = useState(toIsoDate(start))
  const [time, setTime] = useState(formatTime(start))
  const action = useAction()
  const send = async (e) => {
    e.preventDefault()
    const w = await action.run(() => api('POST', `/api/bookings/${a.id}/delay/`, { new_time: fromWarsaw(date, time) }),
      (r) => `Rebooked: ${formatTime(r.old_start)} ${r.old_dock} → ${formatDay(r.start)}, ${formatTime(r.start)}, dock ${r.dock}. No penalty.`)
    if (w) onSaved?.()
  }
  return (
    <form onSubmit={send} className="delay">
      <label>New arrival date<input type="date" value={date} onChange={(e) => setDate(e.target.value)} required /></label>
      <label>New arrival time<input type="time" value={time} onChange={(e) => setTime(e.target.value)} required /></label>
      <button className="primary" disabled={action.busy}>Report delay</button>
      <ErrorMessage>{action.error}</ErrorMessage><SuccessMessage>{action.ok}</SuccessMessage>
    </form>
  )
}

export function Delays() {
  const { data, reload } = useData('/api/bookings/?status=planned')
  const [selected, select] = useState(null)
  const list = [...(data?.results || [])].sort((a, b) => a.start.localeCompare(b.start))
  const a = list.find((x) => x.id === selected) || list[0]
  return (
    <Page title="Delay report">
      <div className="two-columns">
        <Card title="Planned bookings">
          <div className="slots">
            {list.map((x) => (
              <button key={x.id} className={`slot list ${a?.id === x.id ? 'selected' : ''}`} onClick={() => select(x.id)}>
                <b>{formatShort(x.start)}</b><span>{x.plate}</span><span>dock {x.dock}</span>{x.delayed && <span className="badge yellow">rebooked</span>}
              </button>
            ))}
            {data && !list.length && <Empty>No planned bookings</Empty>}
          </div>
        </Card>
        {a && (
          <Card title={`${a.number} · ${a.plate}`}>
            <p>Current slot: <b>{formatDay(a.start)}, {formatTime(a.start)}</b>, dock {a.dock}</p>
            <p className="note">The system releases the old slot and books the first free one after your new arrival time.</p>
            <ReportDelay key={a.id} a={a} onSaved={() => { select(a.id); reload() }} />
          </Card>
        )}
      </div>
    </Page>
  )
}

export function Penalties({ all }) {
  const { data } = useData('/api/penalties/')
  return (
    <Page title="Penalties">
      <Card>
        <p className="note">Amounts follow the contract with the carrier.</p>
        <Table empty="No penalties" rows={data} columns={[
          ['Booking', (k) => <b>{k.number}</b>], ...(all ? [['Carrier', (k) => k.carrier]] : []), ['Truck', (k) => k.plate], ['Slot', (k) => formatShort(k.start)],
          ['Reason', (k) => <span className={`badge ${k.type === 'no_show' ? 'red' : 'yellow'}`}>{PENALTIES[k.type]}</span>], ['Charged', (k) => formatShort(k.charged)],
        ]} />
      </Card>
    </Page>
  )
}

export function MySlot() {
  const { data, reload } = useData('/api/my-slot/', 10)
  const a = data?.bookings[0]
  if (!data) return <Empty>Loading…</Empty>
  if (!a) return <Card><Empty>No upcoming slot</Empty></Card>
  const go = ['at_gate', 'at_dock', 'in_progress'].includes(a.status)
  return (
    <div className="phone">
      <Card extraClass={go ? 'go' : ''}>
        <div className="card-top"><span>{a.number}</span><Status s={a.status} /></div>
        <p className="dock-large">{a.dock}</p>
        <p className="large">{formatTime(a.start)}</p>
        <p>{formatDay(a.start)} · {a.plate}</p>
        <p className="note">{{
          planned: 'Arrive up to 15 min before your slot.', at_gate: `Drive to dock ${a.dock} now.`,
          in_yard: 'You are early. Wait in the yard, we will call you.', waiting_list: 'You are on the waiting list. The dock appears here.',
          at_dock: 'The team is checking your documents.', in_progress: 'Loading in progress.', finished: 'Finished. You can leave.',
        }[a.status]}</p>
      </Card>
      {a.status === 'planned' && <Card title="Running late?"><ReportDelay key={a.id} a={a} onSaved={reload} /></Card>}
    </div>
  )
}
