import BackupTab from "@/cashier/components/settings/BackupTab";

// تصدير بيانات المحل: أداة، لا إعداد — عنوانها القديم /settings/pos/tools/backup
// يحوّل إلى هنا، والمكوّن نفسه كان بلا أي مسار يصله.
export default function BackupExportPage() {
  return (
    <div className="mx-auto w-full max-w-3xl p-4">
      <BackupTab />
    </div>
  );
}
