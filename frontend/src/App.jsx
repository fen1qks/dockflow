import { useCallback, useEffect, useState } from 'react'
import QRCode from 'qrcode'
import { api, refresh, onLogout, setToken, useData } from './api.js'
import { ErrorMessage, SuccessMessage, Dialog, Empty, formatDay, formatTime, useAction } from './shared.jsx'
import * as P from './pages/carrier.jsx'
import * as Y from './pages/yard.jsx'
import * as R from './pages/reports.jsx'
import * as A from './pages/admin.jsx'

const ROLE = {
  forwarder: ['Carrier portal', [
    ['bookings', 'My bookings', (p) => <P.Bookings {...p} />], ['book', 'Book a slot', (p) => <P.BookingForm {...p} />],
    ['vehicles', 'Vehicles', () => <P.Vehicles />], ['drivers', 'Drivers', () => <P.Drivers />],
    ['delay', 'Delay report', () => <P.Delays />], ['penalties', 'Penalties', () => <P.Penalties />]]],
  driver: ['Driver', [['slot', 'My slot', () => <P.MySlot />]]],
  dispatcher: ['Dispatcher', [
    ['yard', 'Yard & docks', () => <Y.Yard />], ['gate', 'Gate', () => <Y.Gate />], ['waiting', 'Waiting list', () => <Y.Yard view="list" />],
    ['bookings', 'Bookings', (p) => <P.Bookings all {...p} />], ['alerts', 'Alerts', () => <Y.Yard view="alerts" />]]],
  security: ['Gate security', [['gate', 'Gate', () => <Y.Gate />]]],
  team_leader: ['Dock tablet', [['tablet', 'Dock tablet', (p) => <Y.Tablet {...p} />], ['teams', 'Team statistics', () => <R.Teams statsOnly />]]],
  manager: ['Manager reports', [
    ['dashboard', 'Dashboard', () => <R.Dashboard />], ['monthly', 'Monthly report', () => <R.Monthly />], ['teams', 'Teams', () => <R.Teams />],
    ['carriers', 'Carriers', () => <R.Carriers />], ['model', 'Time model', () => <R.Model />], ['penalties', 'Penalties', () => <P.Penalties all />],
    ['export', 'Export CSV', () => <R.Export />]]],
  admin: ['Administration', [
    ['centre', 'Centre & docks', () => <A.Centre />], ['cameras', 'Cameras', () => <A.Cameras />], ['shifts', 'Teams & shifts', (p) => <A.Shifts {...p} />],
    ['dictionaries', 'Dictionaries', () => <A.Dictionaries />], ['users', 'Users', () => <A.Users />], ['audit', 'Audit log', () => <A.Audit />]]],
}

function Login({ demo, onLogin }) {
  const [f, setForm] = useState({ email: '', password: '', code: '' })
  const [code, setCode] = useState(false)
  const a = useAction()
  const signIn = async (data) => {
    const w = await a.run(async () => {
      try { return await api('POST', '/api/auth/login/', data) } catch (e) {
        if (e.data?.totp_required) setCode(true)
        throw e
      }
    })
    if (w) onLogin(w)
  }
  return (
    <main className="login">
      <form onSubmit={(e) => { e.preventDefault(); signIn(f) }}>
        <p className="logo">DockFlow</p>
        <p>Slot booking and automatic dock allocation</p>
        <label>E-mail<input type="email" autoComplete="username" required value={f.email} onChange={(e) => setForm({ ...f, email: e.target.value })} /></label>
        <label>Password<input type="password" autoComplete="current-password" required value={f.password} onChange={(e) => setForm({ ...f, password: e.target.value })} /></label>
        {code && <label>6-digit code<input inputMode="numeric" autoComplete="one-time-code" maxLength="6" value={f.code} onChange={(e) => setForm({ ...f, code: e.target.value })} /></label>}
        <ErrorMessage>{a.error}</ErrorMessage>
        <button className="primary" disabled={a.busy}>Sign in</button>
      </form>
      {demo?.demo && (
        <section>
          <h2>Demo accounts</h2>
          <div className="accounts">
            {demo.accounts.map((k) => (
              <button key={k.email} disabled={a.busy} onClick={() => { setForm({ email: k.email, password: demo.password, code: '' }); signIn({ email: k.email, password: demo.password }) }}><b>{k.label}</b><span>{k.email}</span></button>
            ))}
          </div>
        </section>
      )}
    </main>
  )
}

function TwoFactor({ onClose, onEnabled }) {
  const [data, setData] = useState(null)
  const [image, setImage] = useState('')
  const [code, setCode] = useState('')
  const a = useAction()
  useEffect(() => {
    a.run(() => api('POST', '/api/auth/2fa/')).then(async (w) => { if (w) { setData(w); setImage(await QRCode.toDataURL(w.uri, { margin: 1, width: 200 })) } })
  }, [])
  return (
    <Dialog title="Two-factor authentication" onClose={onClose}>
      {data && (
        <>
          <p>Scan the code in an authenticator app and enter the 6 digits.</p>
          {image && <img src={image} alt="QR code" width="200" height="200" />}
          <p className="note">Manual key: <code>{data.secret}</code></p>
          <div className="row left"><input aria-label="6-digit code" inputMode="numeric" maxLength="6" value={code} onChange={(e) => setCode(e.target.value)} />
            <button className="primary" disabled={code.length !== 6} onClick={async () => { if (await a.run(() => api('PUT', '/api/auth/2fa/', { code }), 'Two-factor authentication is on')) onEnabled() }}>Turn on</button></div>
        </>
      )}
      <ErrorMessage>{a.error}</ErrorMessage><SuccessMessage>{a.ok}</SuccessMessage>
    </Dialog>
  )
}

function DemoBar({ clock, refreshClock, role }) {
  const [busy, setBusy] = useState(false)
  const [playing, setPlaying] = useState(false)
  const step = useCallback(async (data) => {
    setBusy(true)
    try { await api('POST', '/api/demo/step/', data); await refreshClock(); window.dispatchEvent(new Event('dockflow:refresh')) } finally { setBusy(false) }
  }, [refreshClock])
  useEffect(() => {
    if (!playing || busy) return undefined
    const id = setTimeout(() => step({ minutes: 1 }), 900)
    return () => clearTimeout(id)
  }, [playing, busy, step])
  return (
    <footer className="demo">
      <span className="demo-details">Simulation</span><b>{formatDay(clock.now)} {formatTime(clock.now)}</b>
      <button disabled={busy} onClick={() => step({ minutes: 1 })}>+1 min</button>
      <button disabled={busy} onClick={() => step({ minutes: 5 })}>+5</button>
      <button disabled={busy} onClick={() => step({ minutes: 15 })}>+15</button>
      <button disabled={busy} onClick={() => step({ minutes: 60 })}>+60</button>
      <button className={playing ? 'on' : ''} onClick={() => setPlaying(!playing)}>{playing ? 'Pause' : 'Play'}</button>
      {['team_leader', 'dispatcher'].includes(role) && (
        <label>Manual dock
          <select value={clock.manual_dock} onChange={(e) => step({ manual_dock: e.target.value, minutes: 0 })}>
            <option value="">none</option>{Array.from({ length: 12 }, (_, i) => <option key={i}>R{i + 1}</option>)}
          </select>
        </label>
      )}
      <button disabled={busy} onClick={() => step({ reset: true })}>Reset</button>
    </footer>
  )
}

export default function App() {
  const [user, setUser] = useState(undefined)
  const [page, setPage] = useState(() => window.location.hash.slice(2))
  const [menu, setMenu] = useState(false)
  const [totp, setTotp] = useState(false)
  const { data: clock, reload: refreshClock } = useData('/api/demo/clock/', 20)
  const { data: dictionaries } = useData(user ? `/api/dictionaries/?${user.role}` : null)

  useEffect(() => {
    onLogout(() => setUser(null))
    refresh().then((u) => setUser(u || null))
    const f = () => { setPage(window.location.hash.slice(2)); setMenu(false) }
    window.addEventListener('hashchange', f)
    return () => window.removeEventListener('hashchange', f)
  }, [])

  if (user === undefined) return <Empty>Loading…</Empty>
  if (!user) return <Login demo={clock} onLogin={(w) => { setToken(w.access); window.location.hash = ''; setUser(w.user) }} />
  const [title, pages] = ROLE[user.role]
  const active = pages.find((s) => s[0] === page) || pages[0]
  const now = (clock?.demo && clock.now) || dictionaries?.now
  const logout = async () => { await api('POST', '/api/auth/logout/'); setToken(null); setUser(null); setMenu(false) }
  return (
    <div className={`app ${pages.length > 1 ? '' : 'no-menu'}`}>
      <header>
        <span className="logo">DockFlow</span><span className="section">{title}</span>
        <div className="user">
          <button onClick={() => setMenu(!menu)} aria-expanded={menu}>{user.organisation} · {user.email} ▾</button>
          {menu && (
            <div className="dropdown">
              {!['forwarder', 'driver'].includes(user.role) && <button disabled={user.totp} onClick={() => { setTotp(true); setMenu(false) }}>{user.totp ? '2FA is on' : 'Turn on 2FA'}</button>}
              <button onClick={logout}>Sign out</button>
            </div>
          )}
        </div>
      </header>
      {pages.length > 1 && <nav>{pages.map((s) => <a key={s[0]} href={`#/${s[0]}`} className={s === active ? 'active' : ''}>{s[1]}</a>)}</nav>}
      <main className="content" key={active[0]}>{dictionaries && now ? active[2]({ dictionaries, now }) : <Empty>Loading…</Empty>}</main>
      {clock?.demo && <DemoBar clock={clock} refreshClock={refreshClock} role={user.role} />}
      {totp && <TwoFactor onClose={() => setTotp(false)} onEnabled={() => setUser({ ...user, totp: true })} />}
    </div>
  )
}
