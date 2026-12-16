import { useCallback, useEffect, useState, type FC, type FormEvent } from 'react'
import type { Platform } from '@/platform'
import { PageEmpty, PageError, PageLoading, PageNotice } from '@/components/PageState'
import { serverErrorText } from '@/shared/serverError'

/**
 * Team, wired to the shop: members from GET users, pending invitations
 * from GET invitations, invite via POST tenants/{id}/invitations, role
 * change via PUT tenants/{id}/members/{userId}, removal via DELETE the
 * same, invitation revoke via DELETE invitations/{id}, the permission
 * matrix from GET roles/matrix, and the audit tab from GET activity.
 * It used to keep five invented staff and a sample audit log in local
 * state; toggling a member "active" changed nothing anywhere.
 */

export interface StaffMember {
  readonly id: string
  readonly full_name?: string | null
  readonly email: string
  readonly role_code?: string | null
}

interface Invitation {
  readonly id: string
  readonly email: string
  readonly role_code?: string | null
  readonly status: string
}

interface RoleOut {
  readonly code: string
  readonly name: string
  readonly permissions: readonly string[]
}

interface PermissionOut {
  readonly code: string
  readonly resource: string
  readonly action: string
}

interface ActivityRow {
  readonly event_key?: string
  readonly kind: string
  readonly doc?: string | null
  readonly detail?: string | null
  readonly amount?: string | null
  readonly actor_name?: string | null
  readonly occurred_at: string
}

const ROLE_LABELS: Record<string, string> = {
  owner: 'المالك',
  admin: 'مدير عام',
  manager: 'مدير فرع',
  cashier: 'كاشير',
  staff: 'موظف',
  stock_keeper: 'أمين مخزن',
  accountant: 'محاسب',
}

const INVITABLE_ROLES = ['cashier', 'staff', 'manager'] as const

const thStyle = { padding: '0.75rem 1rem' } as const
const tdStyle = { padding: '0.75rem 1rem' } as const
const tableStyle = { width: '100%', borderCollapse: 'collapse', textAlign: 'right', fontSize: '0.9rem' } as const
const headRowStyle = { background: '#f1f5f9', borderBottom: '1px solid #cbd5e1' } as const
const labelStyle = { display: 'block', fontSize: '0.85rem', fontWeight: 600, marginBottom: '0.35rem' } as const

function roleLabel(code: string | null | undefined): string {
  if (!code) return '—'
  return ROLE_LABELS[code] ?? code
}

export const TeamView: FC<{ readonly platform: Platform }> = ({ platform }) => {
  const [members, setMembers] = useState<readonly StaffMember[]>([])
  const [invitations, setInvitations] = useState<readonly Invitation[]>([])
  const [roles, setRoles] = useState<readonly RoleOut[]>([])
  const [permissions, setPermissions] = useState<readonly PermissionOut[]>([])
  const [activity, setActivity] = useState<readonly ActivityRow[]>([])
  const [tenantId, setTenantId] = useState('')
  const [activeSubTab, setActiveSubTab] = useState<'members' | 'permissions' | 'audit'>('members')
  const [showAddModal, setShowAddModal] = useState(false)
  const [inviteEmail, setInviteEmail] = useState('')
  const [inviteRole, setInviteRole] = useState<string>('cashier')
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)

  const load = useCallback(async () => {
    try {
      const session = await platform.auth.getSession()
      if (session?.tenant?.id) setTenantId(session.tenant.id)
      const [membersResult, invitesResult, matrixResult, activityResult] = await Promise.allSettled([
        platform.http.request<StaffMember[]>('users'),
        platform.http.request<Invitation[]>('invitations'),
        platform.http.request<{ roles?: RoleOut[]; permissions?: PermissionOut[] }>('roles/matrix'),
        platform.http.request<{ items?: ActivityRow[] }>('activity?limit=50'),
      ])
      if (membersResult.status === 'rejected') throw membersResult.reason
      setMembers(Array.isArray(membersResult.value) ? membersResult.value : [])
      setInvitations(
        invitesResult.status === 'fulfilled' && Array.isArray(invitesResult.value)
          ? invitesResult.value
          : [],
      )
      const matrix = matrixResult.status === 'fulfilled' ? matrixResult.value : null
      setRoles(Array.isArray(matrix?.roles) ? matrix.roles : [])
      setPermissions(Array.isArray(matrix?.permissions) ? matrix.permissions : [])
      setActivity(
        activityResult.status === 'fulfilled' && Array.isArray(activityResult.value?.items)
          ? activityResult.value.items
          : [],
      )
      setError(null)
    } catch (e) {
      setError(serverErrorText(e, 'تعذّر قراءة فريق العمل من الخادم. تحقق من الاتصال ثم أعد المحاولة.'))
    } finally {
      setLoading(false)
    }
  }, [platform])

  useEffect(() => {
    const timer = setTimeout(() => void load(), 0)
    return () => clearTimeout(timer)
  }, [load])

  async function run(action: () => Promise<void>, done: string): Promise<boolean> {
    setBusy(true)
    setError(null)
    try {
      await action()
      setNotice(done)
      await load()
      return true
    } catch (e) {
      setError(serverErrorText(e, 'تعذّر تنفيذ العملية على الخادم. لم يُحفظ شيء.'))
      return false
    } finally {
      setBusy(false)
    }
  }

  const handleInvite = async (e: FormEvent): Promise<void> => {
    e.preventDefault()
    if (!inviteEmail.trim() || !tenantId) return
    const ok = await run(
      async () => {
        await platform.http.request(`tenants/${tenantId}/invitations`, {
          method: 'POST',
          body: { email: inviteEmail.trim(), role_code: inviteRole },
        })
      },
      `أُرسلت دعوة إلى ${inviteEmail.trim()} بدور ${roleLabel(inviteRole)}.`,
    )
    if (ok) {
      setShowAddModal(false)
      setInviteEmail('')
    }
  }

  const pendingInvitations = invitations.filter((i) => i.status === 'pending')

  const subTabButton = (tab: typeof activeSubTab, label: string) => (
    <button
      type="button"
      onClick={() => setActiveSubTab(tab)}
      style={{
        padding: '0.75rem 1.25rem',
        border: 'none',
        background: 'none',
        borderBottom: activeSubTab === tab ? '3px solid #0284c7' : '3px solid transparent',
        color: activeSubTab === tab ? '#0284c7' : '#64748b',
        fontWeight: activeSubTab === tab ? 'bold' : 'normal',
        cursor: 'pointer',
        fontSize: '1rem',
      }}
    >
      {label}
    </button>
  )

  return (
    <div className="workstation__content" dir="rtl" style={{ padding: '1.5rem', overflowY: 'auto' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '1.5rem', flexWrap: 'wrap', gap: '1rem' }}>
        <div>
          <h2 style={{ fontSize: '1.5rem', fontWeight: 'bold', margin: 0 }}>إدارة الموظفين والصلاحيات</h2>
          <p style={{ color: '#64748b', fontSize: '0.9rem', margin: '0.25rem 0 0 0' }}>
            فريق العمل والدعوات والصلاحيات وسجل النشاط — من خادم المتجر مباشرة
          </p>
        </div>
        <button
          type="button"
          onClick={() => setShowAddModal(true)}
          style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', backgroundColor: '#0284c7', color: 'white', border: 'none', borderRadius: '6px', padding: '0.6rem 1.25rem', fontWeight: 600, cursor: 'pointer' }}
        >
          دعوة موظف جديد
        </button>
      </div>

      <div style={{ display: 'flex', gap: '0.5rem', borderBottom: '2px solid #e2e8f0', marginBottom: '1.5rem' }}>
        {subTabButton('members', 'الأعضاء والدعوات')}
        {subTabButton('permissions', 'مصفوفة الصلاحيات')}
        {subTabButton('audit', 'سجل النشاط')}
      </div>

      {error && <PageError message={error} onRetry={() => { setLoading(true); void load() }} />}
      {notice && !error && <PageNotice message={notice} />}
      {loading && members.length === 0 && !error ? (
        <PageLoading label="جارٍ قراءة فريق العمل…" />
      ) : activeSubTab === 'members' ? (
        <div>
          {members.length === 0 ? (
            <PageEmpty message="لا أعضاء بعد. ادعُ أول موظف من زر «دعوة موظف جديد»." />
          ) : (
            <div style={{ border: '1px solid #e2e8f0', borderRadius: '8px', overflow: 'hidden', marginBottom: '1.5rem' }}>
              <table style={tableStyle}>
                <thead style={headRowStyle}>
                  <tr>
                    <th style={thStyle}>الاسم</th>
                    <th style={thStyle}>البريد الإلكتروني</th>
                    <th style={thStyle}>الدور الوظيفي</th>
                    <th style={thStyle}>الإجراءات</th>
                  </tr>
                </thead>
                <tbody>
                  {members.map((m) => (
                    <tr key={m.id} style={{ borderBottom: '1px solid #e2e8f0' }}>
                      <td style={{ ...tdStyle, fontWeight: 600 }}>{m.full_name ?? '—'}</td>
                      <td style={{ ...tdStyle, direction: 'ltr', textAlign: 'right' }}>{m.email}</td>
                      <td style={tdStyle}>
                        {m.role_code === 'owner' ? (
                          <span>{roleLabel(m.role_code)}</span>
                        ) : (
                          <select
                            value={m.role_code ?? ''}
                            disabled={busy || !tenantId}
                            aria-label={`دور ${m.full_name ?? m.email}`}
                            onChange={(e) => {
                              const nextRole = e.target.value
                              void run(
                                async () => {
                                  await platform.http.request(`tenants/${tenantId}/members/${m.id}`, {
                                    method: 'PUT',
                                    body: { role_code: nextRole },
                                  })
                                },
                                `غُيّر دور ${m.full_name ?? m.email} إلى ${roleLabel(nextRole)}.`,
                              )
                            }}
                            style={{ padding: '0.35rem 0.5rem', borderRadius: '6px', border: '1px solid #cbd5e1' }}
                          >
                            {m.role_code && !(INVITABLE_ROLES as readonly string[]).includes(m.role_code) && (
                              <option value={m.role_code}>{roleLabel(m.role_code)}</option>
                            )}
                            {INVITABLE_ROLES.map((role) => (
                              <option key={role} value={role}>
                                {roleLabel(role)}
                              </option>
                            ))}
                          </select>
                        )}
                      </td>
                      <td style={tdStyle}>
                        {m.role_code !== 'owner' && (
                          <button
                            type="button"
                            className="boot__button"
                            style={{ background: '#dc2626', padding: '0.35rem 0.75rem', fontSize: '0.85rem' }}
                            disabled={busy || !tenantId}
                            onClick={() => {
                              if (!window.confirm(`إزالة ${m.full_name ?? m.email} من المتجر؟`)) return
                              void run(
                                async () => {
                                  await platform.http.request(`tenants/${tenantId}/members/${m.id}`, {
                                    method: 'DELETE',
                                  })
                                },
                                `أُزيل ${m.full_name ?? m.email} من المتجر.`,
                              )
                            }}
                          >
                            إزالة
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          <h3 style={{ fontSize: '1.1rem', margin: '0 0 0.75rem 0' }}>الدعوات المعلّقة ({pendingInvitations.length})</h3>
          {pendingInvitations.length === 0 ? (
            <PageEmpty message="لا دعوات معلّقة." />
          ) : (
            <div style={{ border: '1px solid #e2e8f0', borderRadius: '8px', overflow: 'hidden' }}>
              <table style={tableStyle}>
                <thead style={headRowStyle}>
                  <tr>
                    <th style={thStyle}>البريد الإلكتروني</th>
                    <th style={thStyle}>الدور</th>
                    <th style={thStyle}>الحالة</th>
                    <th style={thStyle}>الإجراءات</th>
                  </tr>
                </thead>
                <tbody>
                  {pendingInvitations.map((inv) => (
                    <tr key={inv.id} style={{ borderBottom: '1px solid #e2e8f0' }}>
                      <td style={{ ...tdStyle, direction: 'ltr', textAlign: 'right' }}>{inv.email}</td>
                      <td style={tdStyle}>{roleLabel(inv.role_code)}</td>
                      <td style={tdStyle}>بانتظار القبول</td>
                      <td style={tdStyle}>
                        <button
                          type="button"
                          className="boot__button"
                          style={{ background: '#64748b', padding: '0.35rem 0.75rem', fontSize: '0.85rem' }}
                          disabled={busy}
                          onClick={() => {
                            if (!window.confirm(`إلغاء دعوة ${inv.email}؟`)) return
                            void run(
                              async () => {
                                await platform.http.request(`invitations/${inv.id}`, { method: 'DELETE' })
                              },
                              `أُلغيت دعوة ${inv.email}.`,
                            )
                          }}
                        >
                          إلغاء الدعوة
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      ) : activeSubTab === 'permissions' ? (
        permissions.length === 0 || roles.length === 0 ? (
          <PageEmpty message="لا مصفوفة صلاحيات متاحة لهذا الحساب." />
        ) : (
          <div style={{ border: '1px solid #e2e8f0', borderRadius: '8px', overflow: 'auto' }}>
            <table style={tableStyle}>
              <thead style={headRowStyle}>
                <tr>
                  <th style={thStyle}>الصلاحية</th>
                  {roles.map((role) => (
                    <th key={role.code} style={{ ...thStyle, textAlign: 'center' }}>
                      {roleLabel(role.code)}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {permissions.map((perm) => (
                  <tr key={perm.code} style={{ borderBottom: '1px solid #e2e8f0' }}>
                    <td style={{ ...tdStyle, fontFamily: 'monospace', fontSize: '0.85rem' }}>{perm.code}</td>
                    {roles.map((role) => (
                      <td key={role.code} style={{ ...tdStyle, textAlign: 'center' }}>
                        {role.permissions.includes(perm.code) || role.permissions.includes('*')
                          ? '✓'
                          : '—'}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )
      ) : activity.length === 0 ? (
        <PageEmpty message="لا نشاط مسجل بعد." />
      ) : (
        <div style={{ border: '1px solid #e2e8f0', borderRadius: '8px', overflow: 'hidden' }}>
          <table style={tableStyle}>
            <thead style={headRowStyle}>
              <tr>
                <th style={thStyle}>التاريخ والوقت</th>
                <th style={thStyle}>الموظف</th>
                <th style={thStyle}>العملية</th>
                <th style={thStyle}>التفاصيل</th>
                <th style={thStyle}>المبلغ / الكمية</th>
              </tr>
            </thead>
            <tbody>
              {activity.map((row, index) => (
                <tr key={row.event_key ?? `${row.kind}-${index}`} style={{ borderBottom: '1px solid #e2e8f0' }}>
                  <td style={tdStyle}>{new Date(row.occurred_at).toLocaleString('ar-EG')}</td>
                  <td style={tdStyle}>{row.actor_name ?? '—'}</td>
                  <td style={tdStyle}>{row.kind}</td>
                  <td style={tdStyle}>{row.detail ?? row.doc ?? '—'}</td>
                  <td style={tdStyle}>{row.amount ?? '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {showAddModal && (
        <div className="modal-overlay">
          <div className="modal-card">
            <div className="modal-header">
              <h3 style={{ margin: 0, fontSize: '1.15rem' }}>دعوة موظف جديد</h3>
              <button
                type="button"
                onClick={() => setShowAddModal(false)}
                style={{ background: 'none', border: 'none', fontSize: '1.25rem', cursor: 'pointer' }}
              >
                ✕
              </button>
            </div>
            <form onSubmit={(e) => void handleInvite(e)}>
              <div className="modal-body" style={{ display: 'flex', flexDirection: 'column', gap: '1rem' }}>
                <div>
                  <label style={labelStyle} htmlFor="invite-email">
                    البريد الإلكتروني للموظف
                  </label>
                  <input
                    id="invite-email"
                    type="email"
                    required
                    className="pos-search-input"
                    placeholder="employee@store.com"
                    value={inviteEmail}
                    onChange={(e) => setInviteEmail(e.target.value)}
                    style={{ width: '100%', boxSizing: 'border-box', direction: 'ltr', textAlign: 'right' }}
                  />
                </div>
                <div>
                  <label style={labelStyle} htmlFor="invite-role">
                    الدور الوظيفي
                  </label>
                  <select
                    id="invite-role"
                    className="pos-search-input"
                    value={inviteRole}
                    onChange={(e) => setInviteRole(e.target.value)}
                    style={{ width: '100%', boxSizing: 'border-box' }}
                  >
                    {INVITABLE_ROLES.map((role) => (
                      <option key={role} value={role}>
                        {roleLabel(role)}
                      </option>
                    ))}
                  </select>
                </div>
                <p style={{ color: '#64748b', fontSize: '0.85rem', margin: 0 }}>
                  تصل الموظف دعوة بالبريد الإلكتروني، ويُنشئ حسابه بنفسه عند قبولها.
                </p>
              </div>
              <div className="modal-footer">
                <button
                  type="button"
                  className="boot__button"
                  style={{ background: '#64748b' }}
                  onClick={() => setShowAddModal(false)}
                >
                  إلغاء
                </button>
                <button type="submit" className="boot__button" disabled={busy || !inviteEmail.trim() || !tenantId}>
                  إرسال الدعوة
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  )
}
