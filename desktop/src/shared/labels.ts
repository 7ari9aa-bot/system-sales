/**
 * Formal-Arabic names for the server's machine codes, so the owner reads
 * «قراءة المخزون» instead of `inventory:read` and «أُغلقت محادثة» instead
 * of `conversation.closed`.
 *
 * The permission codes are the ones the server actually seeds and enforces
 * (backend/scripts/provision.py RESOURCES × ACTIONS + EXTRA_PERMISSIONS).
 * An unknown code is shown as itself rather than hidden or guessed: a new
 * server permission must stay visible until it gets a name here.
 */

const RESOURCE_LABELS: Record<string, string> = {
  customers: 'العملاء',
  conversations: 'المحادثات',
  products: 'المنتجات',
  inventory: 'المخزون',
  orders: 'الطلبات والمبيعات',
  marketing: 'التسويق',
  ai: 'وكيل الذكاء الاصطناعي',
  analytics: 'التحليلات',
  settings: 'الإعدادات',
  billing: 'الاشتراك والفوترة',
  finance: 'الماليات',
  purchasing: 'المشتريات والموردون',
  pii: 'بيانات العملاء الشخصية',
  pos: 'نقطة البيع',
}

const ACTION_LABELS: Record<string, string> = {
  read: 'قراءة',
  write: 'تعديل',
  approve: 'اعتماد',
  override: 'تجاوز بصلاحية مدير',
  branch_write: 'تعديل إعدادات الفرع',
  read_sensitive: 'قراءة الإعدادات الحساسة',
  emergency_bypass: 'تجاوز طارئ للاعتماد',
}

export function permissionLabel(code: string): string {
  if (code === '*') return 'كل الصلاحيات'
  const [resource, action] = code.split(':')
  const resourceLabel = resource ? RESOURCE_LABELS[resource] : undefined
  const actionLabel = action ? ACTION_LABELS[action] : undefined
  if (resourceLabel && actionLabel) return `${actionLabel} ${resourceLabel}`
  return code
}

/**
 * Activity kinds the server's feed actually emits (backend activity
 * service KINDS). Anything else falls back to the raw kind so a new kind
 * stays visible until it gets a name here.
 */
const ACTIVITY_LABELS: Record<string, string> = {
  sale: 'بيع',
  void: 'إلغاء فاتورة',
  return: 'مرتجع',
  exchange: 'استبدال',
  purchase: 'استلام بضاعة',
  supplier_return: 'مرتجع لمورد',
  supplier_payment: 'دفعة لمورد',
  expense: 'مصروف',
  inventory: 'حركة مخزون',
  shift: 'وردية',
}

export function activityLabel(kind: string): string {
  return ACTIVITY_LABELS[kind] ?? kind
}
