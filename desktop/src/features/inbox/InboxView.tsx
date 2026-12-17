import { useCallback, useEffect, useMemo, useRef, useState, type ChangeEvent, type FC } from 'react'
import type { Platform } from '@/platform'
import { PageEmpty, PageError, PageLoading } from '@/components/PageState'
import { serverErrorText } from '@/shared/serverError'

/**
 * The workstation inbox, wired to the shop's real conversations:
 * GET inbox (the §137 read model the web inbox uses — last message,
 * unread, channel), GET conversations/{id}/messages, POST …/messages to
 * reply on the customer's own channel, POST …/read on open, POST …/close
 * to close. It used to render four invented customers and append replies
 * locally, with an AI toggle that toggled nothing on any server — there
 * is no per-conversation AI switch endpoint, so the toggle is gone rather
 * than decorative. Channel identity stays true to each platform's name
 * and colour; the web inbox designs themselves are untouched.
 */

export interface Conversation {
  readonly id: string
  readonly customer_name?: string | null
  readonly customer_phone?: string | null
  readonly channel: string
  readonly status?: string
  readonly unread_count?: number
  readonly last_message_at?: string | null
  readonly last_message_preview?: string | null
  readonly last_message_direction?: string | null
}

export interface ChatMessage {
  readonly id: string
  readonly direction: string
  readonly sender_type?: string | null
  readonly body?: string | null
  readonly media_url?: string | null
  readonly media_type?: string | null
  readonly content_type?: string | null
  readonly status?: string | null
  readonly error?: string | null
  readonly deleted?: boolean
  readonly created_at?: string
}

const CHANNELS: Record<string, { label: string; color: string }> = {
  whatsapp: { label: 'WhatsApp', color: '#128c4a' },
  messenger: { label: 'Messenger', color: '#0084ff' },
  facebook: { label: 'Messenger', color: '#0084ff' },
  instagram: { label: 'Instagram', color: '#c13584' },
  telegram: { label: 'Telegram', color: '#229ed9' },
  webchat: { label: 'محادثة الموقع', color: '#0f6b5c' },
}

function channelOf(channel: string): { label: string; color: string } {
  return CHANNELS[channel] ?? { label: channel, color: '#0f6b5c' }
}

function timeLabel(iso: string | null | undefined): string {
  if (!iso) return ''
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return ''
  const today = new Date()
  const sameDay = date.toDateString() === today.toDateString()
  return sameDay
    ? date.toLocaleTimeString('ar-EG', { hour: '2-digit', minute: '2-digit' })
    : date.toLocaleDateString('ar-EG', { day: '2-digit', month: '2-digit' })
}

export const InboxView: FC<{ readonly platform: Platform }> = ({ platform }) => {
  const [conversations, setConversations] = useState<readonly Conversation[]>([])
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [messages, setMessages] = useState<readonly ChatMessage[]>([])
  const [replyText, setReplyText] = useState('')
  const [loading, setLoading] = useState(true)
  const [messagesLoading, setMessagesLoading] = useState(false)
  const [sending, setSending] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [sendError, setSendError] = useState<string | null>(null)
  const [search, setSearch] = useState('')
  const [channelFilter, setChannelFilter] = useState('all')
  const [unreadOnly, setUnreadOnly] = useState(false)
  const [attaching, setAttaching] = useState(false)
  const fileRef = useRef<HTMLInputElement | null>(null)
  const selectedRef = useRef<string | null>(null)
  useEffect(() => {
    selectedRef.current = selectedId
  }, [selectedId])

  const loadList = useCallback(async () => {
    try {
      const res = await platform.http.request<{ items?: Conversation[] }>('inbox?limit=50')
      const items = Array.isArray(res?.items) ? res.items : []
      setConversations(items)
      setError(null)
      if (!selectedRef.current && items.length > 0) setSelectedId(items[0]!.id)
    } catch (e) {
      setError(serverErrorText(e, 'تعذّر قراءة صندوق الوارد من الخادم. تحقق من الاتصال ثم أعد المحاولة.'))
    } finally {
      setLoading(false)
    }
  }, [platform.http])

  const loadMessages = useCallback(
    async (conversationId: string) => {
      try {
        const res = await platform.http.request<{ items?: ChatMessage[] }>(
          `conversations/${conversationId}/messages?limit=100`,
        )
        if (selectedRef.current !== conversationId) return
        setMessages(Array.isArray(res?.items) ? res.items : [])
      } catch (e) {
        if (selectedRef.current === conversationId) {
          setSendError(serverErrorText(e, 'تعذّر قراءة رسائل هذه المحادثة من الخادم.'))
        }
      } finally {
        if (selectedRef.current === conversationId) setMessagesLoading(false)
      }
    },
    [platform.http],
  )

  useEffect(() => {
    const first = setTimeout(() => void loadList(), 0)
    const timer = setInterval(() => void loadList(), 30000)
    return () => {
      clearTimeout(first)
      clearInterval(timer)
    }
  }, [loadList])

  useEffect(() => {
    if (!selectedId) return
    const timer = setTimeout(() => void loadMessages(selectedId), 0)
    // Opening a conversation marks it read on the server, like the web inbox.
    void platform.http
      .request(`conversations/${selectedId}/read`, { method: 'POST' })
      .then(() => {
        setConversations((prev) =>
          prev.map((c) => (c.id === selectedId ? { ...c, unread_count: 0 } : c)),
        )
      })
      .catch(() => {})
    return () => clearTimeout(timer)
  }, [selectedId, loadMessages, platform.http])

  const currentConv = conversations.find((c) => c.id === selectedId)

  const channelsPresent = useMemo(
    () => [...new Set(conversations.map((c) => c.channel))],
    [conversations],
  )
  const visibleConversations = useMemo(() => {
    const q = search.trim().toLowerCase()
    return conversations.filter((c) => {
      if (channelFilter !== 'all' && c.channel !== channelFilter) return false
      if (unreadOnly && (c.unread_count ?? 0) === 0) return false
      if (!q) return true
      return (
        (c.customer_name ?? '').toLowerCase().includes(q) ||
        (c.customer_phone ?? '').includes(q) ||
        (c.last_message_preview ?? '').toLowerCase().includes(q)
      )
    })
  }, [conversations, search, channelFilter, unreadOnly])

  const handleSendReply = async (): Promise<void> => {
    const body = replyText.trim()
    if (!body || !selectedId || sending) return
    setSending(true)
    setSendError(null)
    try {
      await platform.http.request(`conversations/${selectedId}/messages`, {
        method: 'POST',
        body: { body },
      })
      setReplyText('')
      await loadMessages(selectedId)
      void loadList()
    } catch (e) {
      // The text stays in the box: a failed send must never look sent.
      setSendError(serverErrorText(e, 'تعذّر إرسال الرسالة. لم تُرسل — تحقق من الاتصال وحاول مجددًا.'))
    } finally {
      setSending(false)
    }
  }

  const handleClose = async (): Promise<void> => {
    if (!selectedId || !currentConv) return
    if (
      !window.confirm(
        `إغلاق محادثة ${currentConv.customer_name ?? currentConv.customer_phone ?? 'العميل'}؟ لن يمكن الرد عليها بعد الإغلاق من هذه المحطة.`,
      )
    ) {
      return
    }
    try {
      await platform.http.request(`conversations/${selectedId}/close`, { method: 'POST' })
      await loadList()
    } catch (e) {
      setSendError(serverErrorText(e, 'تعذّر إغلاق المحادثة من الخادم.'))
    }
  }

  const handleAttachFile = async (event: ChangeEvent<HTMLInputElement>): Promise<void> => {
    const file = event.target.files?.[0]
    if (fileRef.current) fileRef.current.value = ''
    if (!file || !selectedId || attaching) return
    if (!platform.http.upload) {
      setSendError('إرسال الملفات غير متاح في هذا الإصدار من المحطة.')
      return
    }
    setAttaching(true)
    setSendError(null)
    try {
      const bytes = new Uint8Array(await file.arrayBuffer())
      const uploaded = await platform.http.upload<{ media_id?: string }>(
        `conversations/${selectedId}/media`,
        bytes,
        {
          'Content-Type': file.type || 'application/octet-stream',
          'X-Filename': encodeURIComponent(file.name),
        },
      )
      if (!uploaded?.media_id) throw new Error('media_upload_missing_id')
      const caption = replyText.trim()
      await platform.http.request(`conversations/${selectedId}/messages`, {
        method: 'POST',
        body: { media_id: uploaded.media_id, ...(caption ? { body: caption } : {}) },
      })
      setReplyText('')
      await loadMessages(selectedId)
      void loadList()
    } catch (e) {
      setSendError(
        serverErrorText(e, 'تعذّر إرسال الملف. لم يصل العميل — تحقق من نوع الملف وحجمه والاتصال ثم أعد المحاولة.'),
      )
    } finally {
      setAttaching(false)
    }
  }

  if (loading && conversations.length === 0) {
    return (
      <div style={{ padding: '1rem' }}>
        <PageLoading label="جارٍ قراءة صندوق الوارد…" />
      </div>
    )
  }
  if (error && conversations.length === 0) {
    return (
      <div style={{ padding: '1rem' }}>
        <PageError message={error} onRetry={() => void loadList()} />
      </div>
    )
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: '100%', minHeight: 0, gap: '1rem', padding: '1rem' }}>
      {error && <PageError message={error} onRetry={() => void loadList()} />}
      <div style={{ display: 'grid', gridTemplateColumns: '320px 1fr', flex: 1, minHeight: 0, gap: '1rem' }}>
        {/* Conversations List */}
        <div style={{ border: '1px solid var(--fh-line)', borderRadius: 'var(--fh-radius)', background: 'var(--fh-surface)', display: 'flex', flexDirection: 'column', overflow: 'hidden' }}>
          <div style={{ padding: '0.85rem 1rem', borderBottom: '1px solid var(--fh-line)', fontWeight: 600, display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <span>صندوق الوارد الموحد</span>
            <button
              type="button"
              className="boot__button"
              onClick={() => {
                void loadList()
                if (selectedId) void loadMessages(selectedId)
              }}
            >
              تحديث
            </button>
          </div>
          <div style={{ padding: '0.65rem 1rem', borderBottom: '1px solid var(--fh-line)', display: 'flex', flexDirection: 'column', gap: '0.5rem' }}>
            <input
              type="text"
              className="pos-search-input"
              placeholder="بحث باسم العميل أو رقمه أو نص الرسالة…"
              aria-label="بحث في المحادثات"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              style={{ width: '100%', boxSizing: 'border-box', padding: '0.5rem 0.75rem' }}
            />
            <div style={{ display: 'flex', gap: '0.5rem', alignItems: 'center', flexWrap: 'wrap' }}>
              <select
                className="pos-search-input"
                aria-label="فلتر القناة"
                value={channelFilter}
                onChange={(e) => setChannelFilter(e.target.value)}
                style={{ padding: '0.4rem 0.6rem', flex: 1 }}
              >
                <option value="all">كل القنوات</option>
                {channelsPresent.map((channel) => (
                  <option key={channel} value={channel}>
                    {channelOf(channel).label}
                  </option>
                ))}
              </select>
              <label style={{ display: 'inline-flex', alignItems: 'center', gap: '0.35rem', fontSize: '0.85rem', cursor: 'pointer' }}>
                <input
                  type="checkbox"
                  checked={unreadOnly}
                  onChange={(e) => setUnreadOnly(e.target.checked)}
                />
                غير المقروءة فقط
              </label>
            </div>
          </div>
          <div style={{ flex: 1, overflowY: 'auto' }}>
            {conversations.length === 0 ? (
              <PageEmpty message="لا محادثات بعد. ستظهر هنا محادثات العملاء من القنوات المرتبطة فور وصولها." />
            ) : visibleConversations.length === 0 ? (
              <PageEmpty message="لا محادثات مطابقة للبحث أو الفلتر الحالي." />
            ) : (
              visibleConversations.map((c) => {
                const channel = channelOf(c.channel)
                return (
                  <div
                    key={c.id}
                    role="button"
                    tabIndex={0}
                    onClick={() => { setMessagesLoading(true); setSelectedId(c.id) }}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter' || e.key === ' ') { setMessagesLoading(true); setSelectedId(c.id) }
                    }}
                    style={{
                      padding: '0.85rem 1rem',
                      borderBottom: '1px solid var(--fh-line)',
                      cursor: 'pointer',
                      background: selectedId === c.id ? 'rgba(15, 107, 92, 0.08)' : 'transparent',
                      borderInlineStart: selectedId === c.id ? '3px solid var(--fh-accent)' : '3px solid transparent',
                    }}
                  >
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.25rem' }}>
                      <span style={{ fontWeight: 600, fontSize: '0.95rem' }}>
                        {c.customer_name ?? c.customer_phone ?? 'عميل'}
                      </span>
                      <span style={{ fontSize: '0.75rem', color: 'var(--fh-ink-muted)' }}>
                        {timeLabel(c.last_message_at)}
                      </span>
                    </div>
                    <div style={{ fontSize: '0.8rem', color: 'var(--fh-ink-muted)', marginBottom: '0.35rem', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                      {c.last_message_preview ?? '—'}
                    </div>
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                      <span style={{ fontSize: '0.75rem', color: channel.color, fontWeight: 600 }}>
                        {channel.label}
                      </span>
                      {(c.unread_count ?? 0) > 0 && (
                        <span style={{ background: '#ef4444', color: '#fff', fontSize: '0.75rem', padding: '0.1rem 0.45rem', borderRadius: '999px', fontWeight: 700 }}>
                          {c.unread_count}
                        </span>
                      )}
                    </div>
                  </div>
                )
              })
            )}
          </div>
        </div>

        {/* Chat Thread */}
        {currentConv ? (
          <div style={{ border: '1px solid var(--fh-line)', borderRadius: 'var(--fh-radius)', background: 'var(--fh-surface)', display: 'flex', flexDirection: 'column', overflow: 'hidden' }}>
            <div style={{ padding: '0.85rem 1.25rem', borderBottom: '1px solid var(--fh-line)', display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
              <div>
                <div style={{ fontWeight: 700, fontSize: '1.05rem' }}>
                  {currentConv.customer_name ?? currentConv.customer_phone ?? 'عميل'}
                </div>
                <div style={{ fontSize: '0.8rem', color: channelOf(currentConv.channel).color, fontWeight: 600 }}>
                  عبر {channelOf(currentConv.channel).label}
                  {currentConv.status === 'closed' ? ' — محادثة مغلقة' : ''}
                </div>
              </div>
              {currentConv.status !== 'closed' && (
                <button type="button" className="boot__button" onClick={() => void handleClose()}>
                  إغلاق المحادثة
                </button>
              )}
            </div>

            <div style={{ flex: 1, overflowY: 'auto', padding: '1rem', display: 'flex', flexDirection: 'column', gap: '0.75rem' }}>
              {messagesLoading && messages.length === 0 ? (
                <PageLoading label="جارٍ قراءة الرسائل…" />
              ) : messages.length === 0 ? (
                <PageEmpty message="لا رسائل في هذه المحادثة بعد." />
              ) : (
                messages.map((m) => {
                  const isOutgoing = m.direction === 'outbound'
                  const isAi = m.sender_type === 'ai' || m.sender_type === 'agent_ai'
                  return (
                    <div
                      key={m.id}
                      style={{
                        alignSelf: isOutgoing ? 'flex-start' : 'flex-end',
                        maxWidth: '70%',
                        padding: '0.65rem 0.95rem',
                        borderRadius: 'var(--fh-radius)',
                        background: isOutgoing && !isAi ? '#0f6b5c' : isAi ? '#e0f2fe' : 'rgba(0,0,0,0.06)',
                        color: isOutgoing && !isAi ? '#fff' : 'var(--fh-ink)',
                      }}
                    >
                      {isAi && (
                        <div style={{ fontSize: '0.75rem', color: '#0369a1', fontWeight: 600, marginBottom: '0.2rem' }}>
                          رد وكيل الذكاء الاصطناعي:
                        </div>
                      )}
                      <div style={{ fontSize: '0.95rem', whiteSpace: 'pre-wrap' }}>
                        {m.deleted
                          ? 'حُذفت هذه الرسالة.'
                          : (m.body ?? (m.media_url ? 'وسائط مرفقة' : '—'))}
                      </div>
                      {m.media_url && !m.deleted && (m.media_type === 'image' || m.content_type === 'image') && (
                        <a href={m.media_url} target="_blank" rel="noreferrer">
                          <img
                            src={m.media_url}
                            alt="صورة مرفقة في المحادثة"
                            style={{ display: 'block', maxWidth: '100%', maxHeight: '260px', borderRadius: 'var(--fh-radius)', marginTop: '0.4rem' }}
                          />
                        </a>
                      )}
                      {m.media_url && !m.deleted && (m.media_type === 'audio' || m.content_type === 'audio') && (
                        <audio controls src={m.media_url} style={{ display: 'block', maxWidth: '100%', marginTop: '0.4rem' }} />
                      )}
                      {m.media_url && !m.deleted && (m.media_type === 'video' || m.content_type === 'video') && (
                        <video controls src={m.media_url} style={{ display: 'block', maxWidth: '100%', maxHeight: '260px', marginTop: '0.4rem' }} />
                      )}
                      {m.media_url && !m.deleted && (
                        <a
                          href={m.media_url}
                          target="_blank"
                          rel="noreferrer"
                          style={{ fontSize: '0.8rem', color: isOutgoing && !isAi ? '#fff' : 'var(--fh-accent)' }}
                        >
                          فتح الوسائط المرفقة
                        </a>
                      )}
                      {m.error && (
                        <div style={{ fontSize: '0.75rem', color: '#dc2626', marginTop: '0.25rem' }}>
                          لم تُسلَّم هذه الرسالة إلى العميل.
                        </div>
                      )}
                      <div style={{ fontSize: '0.75rem', textAlign: 'end', marginTop: '0.25rem', opacity: 0.8 }}>
                        {timeLabel(m.created_at)}
                      </div>
                    </div>
                  )
                })
              )}
            </div>

            {sendError && (
              <div style={{ padding: '0 0.85rem' }}>
                <PageError message={sendError} />
              </div>
            )}
            <div style={{ padding: '0.85rem', borderTop: '1px solid var(--fh-line)', display: 'flex', gap: '0.5rem', alignItems: 'flex-end' }}>
              <input
                ref={fileRef}
                type="file"
                accept="image/*,audio/*,video/*,.pdf,.doc,.docx,.xls,.xlsx"
                onChange={(event) => void handleAttachFile(event)}
                style={{ display: 'none' }}
                data-testid="attach-input"
              />
              <button
                type="button"
                className="boot__button"
                style={{ background: 'var(--fh-ink-muted)' }}
                disabled={currentConv.status === 'closed' || sending || attaching}
                title="إرفاق صورة أو ملف وإرساله على قناة العميل"
                onClick={() => fileRef.current?.click()}
              >
                {attaching ? 'جارٍ إرسال الملف…' : 'إرفاق ملف'}
              </button>
              <textarea
                className="pos-search-input"
                rows={2}
                placeholder={
                  currentConv.status === 'closed'
                    ? 'المحادثة مغلقة — لا يمكن الرد عليها'
                    : 'اكتب رسالة للعميل… (Enter للإرسال، Shift+Enter لسطر جديد)'
                }
                aria-label="نص الرد"
                value={replyText}
                disabled={currentConv.status === 'closed' || sending}
                onChange={(e) => setReplyText(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && !e.shiftKey) {
                    e.preventDefault()
                    void handleSendReply()
                  }
                }}
                style={{ flex: 1, resize: 'vertical', fontFamily: 'inherit' }}
              />
              <button
                type="button"
                className="boot__button"
                disabled={currentConv.status === 'closed' || sending || !replyText.trim()}
                onClick={() => void handleSendReply()}
              >
                {sending ? 'جارٍ الإرسال…' : 'إرسال'}
              </button>
            </div>
          </div>
        ) : (
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', color: 'var(--fh-ink-muted)' }}>
            اختر محادثة لعرض التفاصيل
          </div>
        )}
      </div>
    </div>
  )
}
