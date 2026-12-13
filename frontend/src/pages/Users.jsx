import { useCallback, useEffect, useState } from 'react'
import { LoaderCircle, Search, ShieldCheck, User as UserIcon } from 'lucide-react'
import ConfirmDialog from '../components/ConfirmDialog'
import { useAuth } from '../auth/authContext'
import { listUsers, updateUser } from '../services/userService'

const PAGE_SIZE = 25

function formatDate(value) {
  if (!value) return '—'
  return new Date(value).toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric' })
}

function RoleBadge({ role }) {
  return role === 'admin' ? (
    <span className="inline-flex items-center gap-1 rounded-full bg-indigo-50 px-2.5 py-0.5 text-xs font-semibold text-indigo-700">
      <ShieldCheck size={12} /> Admin
    </span>
  ) : (
    <span className="inline-flex items-center gap-1 rounded-full bg-slate-100 px-2.5 py-0.5 text-xs font-semibold text-slate-600">
      <UserIcon size={12} /> User
    </span>
  )
}

function StatusBadge({ active }) {
  return active ? (
    <span className="inline-flex items-center gap-1.5 text-xs font-medium text-emerald-700">
      <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" /> Active
    </span>
  ) : (
    <span className="inline-flex items-center gap-1.5 text-xs font-medium text-slate-500">
      <span className="h-1.5 w-1.5 rounded-full bg-slate-400" /> Deactivated
    </span>
  )
}

// What each action does, for the confirmation dialog.
function describe(action, user) {
  const name = user.full_name || user.email
  switch (action) {
    case 'promote':
      return { title: 'Make admin?', message: `${name} will be able to manage documents, discovery and users.`, label: 'Make admin', changes: { role: 'admin' } }
    case 'demote':
      return { title: 'Remove admin access?', message: `${name} will become a normal user and lose access to the admin workspace.`, label: 'Remove admin', changes: { role: 'user' } }
    case 'deactivate':
      return { title: 'Deactivate account?', message: `${name} will be signed out everywhere and will not be able to sign in until reactivated.`, label: 'Deactivate', changes: { is_active: false } }
    default:
      return { title: 'Reactivate account?', message: `${name} will be able to sign in again.`, label: 'Reactivate', changes: { is_active: true } }
  }
}

export default function Users() {
  const { user: me } = useAuth()
  const [searchInput, setSearchInput] = useState('')
  const [search, setSearch] = useState('')
  const [page, setPage] = useState(0)
  const [data, setData] = useState({ items: [], total: 0 })
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [pending, setPending] = useState(null) // { action, user }
  const [saving, setSaving] = useState(false)
  const [saveError, setSaveError] = useState('')

  // Debounce typing in the search box.
  useEffect(() => {
    const timer = setTimeout(() => {
      setSearch(searchInput)
      setPage(0)
    }, 300)
    return () => clearTimeout(timer)
  }, [searchInput])

  const load = useCallback(async () => {
    setLoading(true)
    setError('')
    try {
      setData(await listUsers({ search, limit: PAGE_SIZE, offset: page * PAGE_SIZE }))
    } catch (err) {
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }, [search, page])

  useEffect(() => {
    let cancelled = false
    listUsers({ search, limit: PAGE_SIZE, offset: page * PAGE_SIZE })
      .then((result) => { if (!cancelled) { setData(result); setError('') } })
      .catch((err) => { if (!cancelled) setError(err.message) })
      .finally(() => { if (!cancelled) setLoading(false) })
    return () => { cancelled = true }
  }, [search, page])

  async function confirmChange() {
    const { changes } = describe(pending.action, pending.user)
    setSaving(true)
    setSaveError('')
    try {
      const updated = await updateUser(pending.user.id, changes)
      setData((current) => ({
        ...current,
        items: current.items.map((item) => (item.id === updated.id ? updated : item)),
      }))
      setPending(null)
    } catch (err) {
      setSaveError(err.message)
    } finally {
      setSaving(false)
    }
  }

  const pageCount = Math.max(1, Math.ceil(data.total / PAGE_SIZE))
  const dialog = pending ? describe(pending.action, pending.user) : null

  return (
    <div className="mx-auto max-w-6xl">
      <div className="mb-6">
        <h1 className="text-3xl font-bold tracking-tight text-slate-900">Users</h1>
        <p className="mt-2 max-w-2xl text-[15px] leading-relaxed text-slate-500">
          Everyone with an Ideoscribe account. New sign-ups are normal users; make someone an
          admin here to give them access to this workspace.
        </p>
      </div>

      <section className="rounded-2xl border border-slate-200 bg-white shadow-sm">
        <div className="flex flex-col gap-3 border-b border-slate-200 p-4 sm:flex-row sm:items-center sm:justify-between sm:px-5">
          <p className="text-sm text-slate-500">
            {loading ? 'Loading…' : `${data.total} ${data.total === 1 ? 'account' : 'accounts'}`}
          </p>
          <label className="relative block w-full sm:w-72">
            <span className="sr-only">Search users</span>
            <Search size={16} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" />
            <input
              type="search"
              value={searchInput}
              onChange={(event) => { setSearchInput(event.target.value); setLoading(true) }}
              placeholder="Search by name or email"
              className="w-full rounded-lg border border-slate-300 bg-white py-2 pl-9 pr-3 text-sm text-slate-900 placeholder:text-slate-400 focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-500/20"
            />
          </label>
        </div>

        {error ? (
          <div className="p-8 text-center">
            <p className="text-sm text-red-600">{error}</p>
            <button type="button" onClick={load} className="mt-3 text-sm font-semibold text-indigo-700 hover:underline">Try again</button>
          </div>
        ) : loading && !data.items.length ? (
          <div className="flex items-center justify-center gap-2 p-10 text-sm text-slate-500">
            <LoaderCircle size={16} className="animate-spin" /> Loading users…
          </div>
        ) : !data.items.length ? (
          <p className="p-10 text-center text-sm text-slate-500">No users match “{search}”.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[760px] text-left">
              <thead className="border-b border-slate-200 bg-slate-50 text-xs font-semibold uppercase tracking-wider text-slate-500">
                <tr>
                  <th scope="col" className="px-5 py-3">User</th>
                  <th scope="col" className="px-4 py-3">Role</th>
                  <th scope="col" className="px-4 py-3">Status</th>
                  <th scope="col" className="px-4 py-3">Joined</th>
                  <th scope="col" className="px-4 py-3">Last sign-in</th>
                  <th scope="col" className="px-5 py-3 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className={`divide-y divide-slate-100 text-sm ${loading ? 'opacity-60' : ''}`}>
                {data.items.map((user) => {
                  const isMe = user.id === me?.id
                  return (
                    <tr key={user.id} className="align-middle">
                      <td className="px-5 py-3">
                        <p className="font-medium text-slate-900">
                          {user.full_name}
                          {isMe && <span className="ml-2 text-xs font-normal text-slate-400">(you)</span>}
                        </p>
                        <p className="text-xs text-slate-500">{user.email}</p>
                      </td>
                      <td className="px-4 py-3"><RoleBadge role={user.role} /></td>
                      <td className="px-4 py-3"><StatusBadge active={user.is_active} /></td>
                      <td className="px-4 py-3 text-slate-600">{formatDate(user.created_at)}</td>
                      <td className="px-4 py-3 text-slate-600">{formatDate(user.last_login_at)}</td>
                      <td className="px-5 py-3">
                        {isMe ? (
                          <p className="text-right text-xs text-slate-400">—</p>
                        ) : (
                          <div className="flex justify-end gap-2">
                            <button
                              type="button"
                              onClick={() => { setSaveError(''); setPending({ action: user.role === 'admin' ? 'demote' : 'promote', user }) }}
                              className="rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-semibold text-slate-700 transition hover:border-indigo-200 hover:bg-indigo-50 hover:text-indigo-700"
                            >
                              {user.role === 'admin' ? 'Remove admin' : 'Make admin'}
                            </button>
                            <button
                              type="button"
                              onClick={() => { setSaveError(''); setPending({ action: user.is_active ? 'deactivate' : 'reactivate', user }) }}
                              className={`rounded-lg border px-3 py-1.5 text-xs font-semibold transition ${
                                user.is_active
                                  ? 'border-red-200 text-red-700 hover:bg-red-50'
                                  : 'border-emerald-200 text-emerald-700 hover:bg-emerald-50'
                              }`}
                            >
                              {user.is_active ? 'Deactivate' : 'Reactivate'}
                            </button>
                          </div>
                        )}
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}

        {pageCount > 1 && (
          <div className="flex items-center justify-between border-t border-slate-200 px-5 py-3 text-sm">
            <span className="text-slate-500">Page {page + 1} of {pageCount}</span>
            <div className="flex gap-2">
              <button type="button" disabled={page === 0} onClick={() => { setLoading(true); setPage((p) => p - 1) }} className="rounded-lg border border-slate-200 px-3 py-1.5 font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-40">Previous</button>
              <button type="button" disabled={page + 1 >= pageCount} onClick={() => { setLoading(true); setPage((p) => p + 1) }} className="rounded-lg border border-slate-200 px-3 py-1.5 font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-40">Next</button>
            </div>
          </div>
        )}
      </section>

      {dialog && (
        <ConfirmDialog
          title={dialog.title}
          message={dialog.message}
          confirmLabel={dialog.label}
          busyLabel="Saving…"
          busy={saving}
          error={saveError}
          onConfirm={confirmChange}
          onCancel={() => setPending(null)}
        />
      )}
    </div>
  )
}
