import { useState } from "react";
import { toast } from "sonner";
import { Button } from "@/cashier/components/ui/button";
import { Input } from "@/cashier/components/ui/input";
import { useSetProductReorderLevel } from "@/cashier/api/useStock";
import { levelErrorMessage, parseLevel } from "@/cashier/components/inventory/ReorderLevelCell";
import { INVENTORY_WRITE, mayWrite, usePermissions } from "@/cashier/lib/usePermissions";

/**
 * حد طلب واحد للموديل كله.
 *
 * A clothing shop restocks a size run, not a size: typing a threshold into eight sizes is how a
 * model ends up with no low-stock alert at all. One number here, then every size of the model
 * carries it. Sizes that are archived are left alone by the server.
 */
export default function ModelReorderLevel({ productId, sizes = 0, access: injectedAccess }) {
  const [text, setText] = useState("");
  const [bad, setBad] = useState(false);
  const save = useSetProductReorderLevel();
  // نفس المسار اللي بيتحكم فيه الخادم بـinventory:write، فالزر والحقل بيقفلوا معاه.
  const liveAccess = usePermissions();
  const access = injectedAccess ?? liveAccess;
  const canWrite = mayWrite(access, INVENTORY_WRITE);

  function apply() {
    if (!canWrite) return;
    const level = parseLevel(text);
    if (level === null) {
      setBad(true);
      return;
    }
    setBad(false);
    save.mutate(
      { productId, level },
      {
        onSuccess: (r) => {
          const count = Number(r?.variants) || sizes;
          toast.success(`تم ضبط حد الطلب ${level} على ${count} تركيبة`);
          setText("");
        },
        onError: (error) => toast.error(levelErrorMessage(error)),
      },
    );
  }

  return (
    <div className="flex flex-wrap items-center gap-[3px] rounded-xl border px-3 py-2 border-border bg-card">
      <span className="text-[11px] font-semibold text-foreground">حد التنبيه عند نقص الكمية (لكل المقاسات)</span>
      <Input
        inputMode="numeric"
        dir="ltr"
        value={text}
        disabled={save.isPending || !canWrite}
        title={canWrite ? undefined : "حد الطلب يتطلب صلاحية inventory:write"}
        aria-invalid={bad}
        aria-label="حد إعادة الطلب لكل مقاسات الموديل"
        placeholder="0"
        onChange={(e) => {
          setText(e.target.value);
          setBad(false);
        }}
        onKeyDown={(e) => e.key === "Enter" && apply()}
        className={`num h-8 w-20 text-center text-xs ${bad ? "border-red-500" : ""}`}
      />
      <Button
        type="button"
        size="sm"
        className="h-8"
        disabled={save.isPending || !canWrite || !String(text).trim()}
        title={canWrite ? undefined : "حد الطلب يتطلب صلاحية inventory:write"}
        onClick={apply}
      >
        {save.isPending ? "جارٍ الحفظ…" : "تطبيق على الموديل"}
      </Button>
      <span className="text-[10px] text-muted-foreground">
        يُطبّق هذا الحد على جميع مقاسات الموديل معاً. القيمة 0 تعني إيقاف التنبيه.
      </span>
    </div>
  );
}
