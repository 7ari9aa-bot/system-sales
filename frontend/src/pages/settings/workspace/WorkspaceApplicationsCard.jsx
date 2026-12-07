import React from "react";
import { Lock, Loader2 } from "lucide-react";
import { useI18n } from "@/lib/i18n";
import { api } from "@/lib/api";
import { SettingCard, SettingRow } from "@/components/settings/SettingsShell";
import { SettingsNotice } from "@/components/settings/ui";

/** «التطبيقات في هذا النشاط»: اللي اشتراكه شغال، واللي البوابة قافلاه وليه.
 *
 * القرار مش هنا. الخادم هو اللي بيقرا الاشتراك والتثبيت وإعداد النشاط ويرجّع
 * allowed مع reason لكل تطبيق (GET /applications)، لأن الواجهة ما تعرفش عن
 * الفلوس ولا عن التثبيت. الشاشة بتعرض الحكم وسببه، وبتسيب أي سبب ما تعرفهاش
 * بكودها بدل ما تألّف وصف من عندها — سبب مخترع بيضلّل اللي بيدفع.
 */

/** سبب البوابة كما يكتبه الخادم: ``code`` أو ``code:detail``. */
export function splitReason(reason) {
  const [code, ...rest] = String(reason || "").split(":");
  return { code: code.trim(), detail: rest.join(":").trim() };
}

/** نص السبب بلغة الواجهة، أو الكود نفسه لو السبب مش معروف. */
export function reasonLabel(reason, t) {
  const { code, detail } = splitReason(reason);
  if (!code) return "";
  const key = `workspace.apps.reason.${code}`;
  // t(key, "") بيرجّع "" لو المفتاح مش موجود — علامة إن السبب جديد علينا.
  const translated = t(key, "");
  if (!translated) return detail ? `${code} (${detail})` : code;
  return detail ? t(key, { detail }) : translated;
}

/** الصفوف من غير أي جلب: بتتاخد من الـpayload زي ما الخادم رجّعه. */
export function ApplicationList({ applications, lang, t }) {
  if (!applications || applications.length === 0) {
    return <p className="py-2 text-[12.5px] text-muted-foreground">{t("workspace.apps.empty")}</p>;
  }
  return applications.map((application, index) => (
    <SettingRow
      key={application.key}
      label={lang === "ar" ? application.title_ar : application.title_en}
      desc={application.key}
      last={index === applications.length - 1}
    >
      {application.allowed ? (
        <span className="inline-flex items-center gap-1.5 text-[12px] font-medium text-[var(--st-success)]">
          {t("workspace.apps.allowed")}
        </span>
      ) : (
        <span className="inline-flex items-center gap-1.5 text-[12px] text-muted-foreground">
          <Lock className="h-3.5 w-3.5" />
          {reasonLabel(application.reason, t)}
        </span>
      )}
    </SettingRow>
  ));
}

export default function WorkspaceApplicationsCard() {
  const { t, lang } = useI18n();
  const [applications, setApplications] = React.useState(null);
  const [error, setError] = React.useState("");

  React.useEffect(() => {
    let alive = true;
    // النشاط اللي في سياق الطلب هو اللي بيتسأل عنه — مش نشاط في الـbody.
    api("/applications")
      .then((data) => {
        if (alive) setApplications(data?.applications || []);
      })
      .catch((failure) => {
        if (alive) setError(failure?.message || "failed");
      });
    return () => {
      alive = false;
    };
  }, []);

  return (
    <SettingCard title={t("workspace.apps.title")} desc={t("workspace.apps.desc")}>
      {error && (
        <SettingsNotice tone="error" className="mb-2">
          {t("workspace.apps.failed")}
        </SettingsNotice>
      )}
      {applications === null && !error && (
        <p className="inline-flex items-center gap-2 py-2 text-[12.5px] text-muted-foreground">
          <Loader2 className="h-3.5 w-3.5 animate-spin" />
          {t("workspace.loading")}
        </p>
      )}
      {applications !== null && <ApplicationList applications={applications} lang={lang} t={t} />}
    </SettingCard>
  );
}
