import { useEffect, useState } from 'react'
import { api, useData } from '../api.js'
import { ErrorMessage, SuccessMessage, Card, Dialog, Empty, Page, Table, formatShort, toIsoDate, useAction } from '../shared.jsx'

export function Centre() {
  const { data, reload } = useData('/api/admin/config/')
  const [f, setForm] = useState(null)
  const a = useAction()
  useEffect(() => { if (data) setForm({ centre: data.centre, limits: data.limits }) }, [data])
  if (!f) return <Empty>Loading…</Empty>
  const field = (k, v) => setForm({ ...f, centre: { ...f.centre, [k]: v } })
  return (
    <Page title="Centre & docks">
      <ErrorMessage>{a.error}</ErrorMessage><SuccessMessage>{a.ok}</SuccessMessage>
      <div className="two-columns">
        <Card title={f.centre.name}>
          <div className="row">
            <label>Opens<input type="time" value={f.centre.opens.slice(0, 5)} onChange={(e) => field('opens', e.target.value)} /></label>
            <label>Closes<input type="time" value={f.centre.closes.slice(0, 5)} onChange={(e) => field('closes', e.target.value)} /></label>
            <label>Time buffer [%]<input type="number" min="0" max="100" value={f.centre.buffer} onChange={(e) => field('buffer', e.target.value)} /></label>
          </div>
          <h3>Trucks per hour</h3>
          <div className="limits">
            {f.limits.map((l, i) => (
              <label key={l.hour}>{l.hour}:00<input type="number" min="1" max="50" value={l.trucks} onChange={(e) => setForm({ ...f, limits: f.limits.map((x, j) => (j === i ? { ...x, trucks: e.target.value } : x)) })} /></label>
            ))}
          </div>
          <div className="actions"><button className="primary" disabled={a.busy} onClick={() => a.run(() => api('PATCH', '/api/admin/config/', { centre: { opens: f.centre.opens, closes: f.centre.closes, buffer: f.centre.buffer }, limits: f.limits }), 'Saved')}>Save</button></div>
        </Card>
        <Card title="Docks">
          <Table rows={data.docks} columns={[
            ['Dock', (r) => <b>{r.number}</b>],
            ['Cold', (r) => <input type="checkbox" aria-label={`${r.number} cold`} checked={r.cold} onChange={(e) => a.run(() => api('PATCH', `/api/admin/docks/${r.id}/`, { cold: e.target.checked })).then(reload)} />],
            ['Active', (r) => <input type="checkbox" aria-label={`${r.number} active`} checked={r.active} onChange={(e) => a.run(() => api('PATCH', `/api/admin/docks/${r.id}/`, { active: e.target.checked })).then(reload)} />],
          ]} />
        </Card>
      </div>
    </Page>
  )
}

export function Cameras() {
  const { data, reload } = useData('/api/admin/cameras/')
  const [newKey, setNewKey] = useState(null)
  const a = useAction()
  return (
    <Page title="Cameras">
      <ErrorMessage>{a.error}</ErrorMessage>
      <Card>
        <Table rows={data} columns={[
          ['Camera', (k) => <b>{k.type === 'gate' ? 'Gate' : `Dock ${k.dock}`}</b>], ['Last event', (k) => formatShort(k.last_event)], ['Key (hash)', (k) => <code>{k.key_hash}…</code>],
          ['Active', (k) => <input type="checkbox" aria-label={`Camera ${k.id} active`} checked={k.active} onChange={(e) => a.run(() => api('PATCH', '/api/admin/cameras/', { id: k.id, active: e.target.checked })).then(reload)} />],
          ['', (k) => <button className="small" onClick={async () => setNewKey(await a.run(() => api('POST', '/api/admin/cameras/', { id: k.id })))}>New API key</button>, 'right'],
        ]} />
      </Card>
      {newKey && <Dialog title="New API key" onClose={() => { setNewKey(null); reload() }}><p>Copy it now. Only its hash is stored, the key is not shown again.</p><code className="api-key">{newKey.key}</code></Dialog>}
    </Page>
  )
}

export function Shifts({ now }) {
  const [date, setDate] = useState(toIsoDate(now))
  const { data, reload } = useData(`/api/admin/shifts/?date=${date}`)
  const a = useAction()
  const docks = [...new Map((data?.schedule || []).map((s) => [s.dock_id, s.dock]))]
  const teamSelect = (id, shift) => (
    <select aria-label={`Dock ${id} shift ${shift}`} value={data.schedule.find((s) => s.dock_id === id && s.shift === shift)?.team || ''}
      onChange={(e) => a.run(() => api('PATCH', '/api/admin/shifts/', { dock_id: id, date, shift, team: Number(e.target.value) })).then(reload)}>
      {data.teams.map((t) => <option key={t.id} value={t.id}>Team {t.name}</option>)}
    </select>
  )
  return (
    <Page title="Teams & shifts" toolbar={<input type="date" aria-label="Date" value={date} onChange={(e) => setDate(e.target.value)} />}>
      <ErrorMessage>{a.error}</ErrorMessage>
      <div className="two-columns">
        <Card title="Schedule">
          <Table rowKey={0} empty="No schedule for this day" rows={data ? docks : null} columns={[['Dock', (r) => <b>{r[1]}</b>], ['06:00–14:00', (r) => teamSelect(r[0], 1)], ['14:00–22:00', (r) => teamSelect(r[0], 2)]]} />
        </Card>
        <Card title="Teams"><Table rows={data?.teams} columns={[['Team', (t) => <b>{t.name}</b>], ['Members', (t) => t.members]]} /></Card>
      </div>
    </Page>
  )
}

export function Dictionaries() {
  const { data, reload } = useData('/api/admin/dictionaries/')
  const [result, setResult] = useState(null)
  const a = useAction()
  const importFile = async (e) => {
    const file = e.target.files[0]
    if (!file) return
    const f = new FormData()
    f.append('file', file)
    e.target.value = ''
    setResult(await a.run(() => api('POST', '/api/admin/import/', f)))
    reload()
  }
  const save = (d) => a.run(() => api('PATCH', '/api/admin/dictionaries/', d), 'Saved').then(reload)
  return (
    <Page title="Dictionaries">
      <ErrorMessage>{a.error}</ErrorMessage><SuccessMessage>{a.ok}</SuccessMessage>
      <div className="two-columns">
        <Card title="Goods: initial minutes per pallet">
          <Table rows={data?.goods} columns={[['Goods', (t) => <b>{t.name}</b>], ['Cold', (t) => (t.cold ? 'yes' : '')],
            ['Min / pallet', (t) => <input key={t.minutes} className="narrow" type="number" step="0.1" min="0.1" max="60" defaultValue={t.minutes} aria-label={t.name} onBlur={(e) => e.target.value !== String(t.minutes) && save({ id: t.id, minutes: e.target.value })} />]]} />
          <p className="note">Used until 30 measurements are collected.</p>
        </Card>
        <Card title="Import historical data">
          <p>CSV or Excel with columns <code>goods</code>, <code>pallets</code>, <code>minutes</code>. Outliers above 3× the median are skipped.</p>
          <label className="file">Choose file<input type="file" accept=".csv,.xlsx,.xls" onChange={importFile} /></label>
          {result && (
            <>
              <SuccessMessage>{result.used} of {result.rows} rows used</SuccessMessage>
              <Table rowKey="goods" rows={result.goods} columns={[['Goods', (g) => g.goods], ['Rows', (g) => g.rows, 'numeric'], ['Before', (g) => g.before, 'numeric'], ['After', (g) => <b>{g.after}</b>, 'numeric']]} />
            </>
          )}
        </Card>
      </div>
    </Page>
  )
}

const ROLE = { admin: 'Administrator', manager: 'Manager', dispatcher: 'Dispatcher', security: 'Gate security', team_leader: 'Team leader', forwarder: 'Carrier', driver: 'Driver' }

export function Users() {
  const { data, reload } = useData('/api/admin/users/')
  const [f, setForm] = useState({ email: '', role: 'dispatcher', organisation: '', password: '' })
  const a = useAction()
  const external = ['forwarder', 'driver'].includes(f.role)
  const companies = (data?.organisations || []).filter((o) => (o.type === 'operator') !== external)
  const org = companies.some((o) => o.id === Number(f.organisation)) ? f.organisation : companies[0]?.id
  const add = async (e) => {
    e.preventDefault()
    if (await a.run(() => api('POST', '/api/admin/users/', { ...f, organisation: org }), 'Account created')) { setForm({ ...f, email: '', password: '' }); reload() }
  }
  return (
    <Page title="Users">
      <div className="two-columns wide-left">
        <Card>
          <Table rows={data?.users} columns={[
            ['E-mail', (u) => <b>{u.email}</b>], ['Role', (u) => ROLE[u.role]], ['Organisation', (u) => u.organisation], ['2FA', (u) => (u.totp ? 'on' : 'off')],
            ['Active', (u) => <input type="checkbox" aria-label={`${u.email} active`} checked={u.active} onChange={(e) => a.run(() => api('PATCH', '/api/admin/users/', { id: u.id, active: e.target.checked })).then(reload)} />],
          ]} />
        </Card>
        <Card title="New account">
          <form onSubmit={add}>
            <label>E-mail<input type="email" required value={f.email} onChange={(e) => setForm({ ...f, email: e.target.value })} /></label>
            <label>Role<select value={f.role} onChange={(e) => setForm({ ...f, role: e.target.value })}>{Object.entries(ROLE).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
            <label>Organisation<select value={org || ''} onChange={(e) => setForm({ ...f, organisation: e.target.value })}>{companies.map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}</select></label>
            <label>Initial password<input type="password" autoComplete="new-password" required minLength="10" value={f.password} onChange={(e) => setForm({ ...f, password: e.target.value })} /></label>
            <ErrorMessage>{a.error}</ErrorMessage><SuccessMessage>{a.ok}</SuccessMessage>
            <button className="primary" disabled={a.busy}>Create</button>
          </form>
        </Card>
      </div>
    </Page>
  )
}

export function Audit() {
  const { data } = useData('/api/admin/audit/')
  return (
    <Page title="Audit log">
      <Card><Table rows={data} columns={[['Time', (w) => formatShort(w.time)], ['User', (w) => w.user], ['Operation', (w) => w.operation], ['Table', (w) => w.table], ['Record', (w) => w.record]]} /></Card>
    </Page>
  )
}
