import { Link } from "react-router-dom";
import { useEffect, useState } from "react";
import { ClipboardList, RotateCcw } from "lucide-react";
import { Button } from "@/cashier/components/ui/button";
import { useOptionalLang, useOptionalT } from "@/lib/i18n";

// رأس شاشة تسجيل المرتجع: رقم العملية والتاريخ والموظف، مع رابط سجل المرتجعات.
export default function ReturnHeaderBar({ number, employee, title, numberLabel, logTo = "/cashier/returns/log", logLabel = null }) {
  const t = useOptionalT();
  const lang = useOptionalLang();
  title ??= t("cashier.returns.title", "تسجيل مرتجع");
  numberLabel ??= t("cashier.returns.numberLabel", "رقم المرتجع");
  const [now, setNow] = useState(() => new Date());

  useEffect(() => {
    const id = setInterval(() => setNow(new Date()), 60000);
    return () => clearInterval(id);
  }, []);

  const locale = lang === "en" ? "en-GB" : "ar-EG-u-nu-latn";
  const dayLabel = now.toLocaleDateString(locale, { weekday: "long", day: "2-digit", month: "2-digit", year: "numeric" });
  const timeLabel = now.toLocaleTimeString(locale, { hour: "2-digit", minute: "2-digit" });

  return (
    <header className="flex flex-wrap items-center gap-x-[3px] gap-y-[3px]">
      <div className="min-w-0">
        <h2 className="font-heading flex items-center gap-[3px] text-xl font-extrabold leading-tight">
          <RotateCcw className="h-[18px] w-[18px] text-primary" aria-hidden="true" />
          {title}
        </h2>
        {number ? <p className="num text-[11px] font-semibold text-muted-foreground">{numberLabel} {number}</p> : null}
      </div>

      <div className="flex flex-wrap items-center gap-x-[3px] gap-y-1 text-[11px] text-muted-foreground">
        {/* Date and time are separate elements with a flex gap: a bare space between the
            Latin-digit date and time collapses visually in this RTL layout. */}
        <span className="num font-semibold text-foreground">{dayLabel}</span>
        <span className="num font-semibold text-foreground">{timeLabel}</span>
        <span aria-hidden="true">|</span>
        <span className="font-semibold text-foreground">{employee}</span>
      </div>

      <div className="ms-auto flex items-center gap-[3px]">
        <Button asChild variant="outline" size="sm" className="h-10 gap-[3px] text-[12px] text-muted-foreground">
          <Link to={logTo}>
            <ClipboardList className="h-3.5 w-3.5" />
            {logLabel ?? t("cashier.returns.logLink", "سجل المرتجعات")}
          </Link>
        </Button>
      </div>
    </header>
  );
}