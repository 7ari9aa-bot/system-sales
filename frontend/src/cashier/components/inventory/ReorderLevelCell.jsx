import { useState } from "react";
import { toast } from "sonner";
import { Input } from "@/cashier/components/ui/input";
import { MAX_REORDER_LEVEL } from "@/cashier/api/posApi";
import { useSetReorderLevel } from "@/cashier/api/useStock";
import { INVENTORY_WRITE, mayWrite, usePermissions } from "@/cashier/lib/usePermissions";

/** Parse what was typed. Only a whole number from 0 up is a level; everything else is null. */
export function parseLevel(text) {
  const t = String(text ?? "").trim();
  if (!/^\d{1,7}$/.test(t)) return null;
  const n = Number(t);
  return n <= MAX_REORDER_LEVEL ? n : null;
}

/** Why the server said no, in words the cashier can act on. */
export function levelErrorMessage(error) {
  if (error?.status === 403) return "هذا التعديل للمدير أو المالك فقط";
  if (error?.status === 404) return "هذا الصنف لم يعد موجودًا";
  return "تعذّر حفظ حد الطلب، حاول مرة أخرى";
}

// خلية تعديل حد إعادة الطلب: تحفظ عند الخروج من الحقل أو بالضغط على Enter، ولا ترسل شيئًا إن لم تتغير القيمة.
export default function ReorderLevelCell({ variantId, value, access: injectedAccess }) {
  const [text, setText] = useState(String(value));
  const [bad, setBad] = useState(false);
  const save = useSetReorderLevel();
  // حد الطلب بيتكتب بـPUT /stock/{variant}/reorder-level وده محتاج inventory:write في الخادم.
  // الموظف اللي معاه قراءة بس بيشوف الرقم زي ما هو، والحقل بيتقفل بدل ما يكتب وياخد 403.
  const liveAccess = usePermissions();
  const access = injectedAccess ?? liveAccess;
  const canWrite = mayWrite(access, INVENTORY_WRITE);

  function commit() {
    if (!canWrite) {
      setText(String(value)); // ما فيش كتابة: نرجّع الرقم المخزّن بدل ما نسيب رقم اتكتب وضاع
      return;
    }
    const level = parseLevel(text);
    if (level === null) {
      setBad(true);
      return;
    }
    setBad(false);
    if (level === value) return;
    save.mutate(
      { variantId, level },
      {
        onSuccess: () => toast.success("تم حفظ حد الطلب"),
        onError: (error) => {
          setText(String(value)); // show the level that is really stored
          toast.error(levelErrorMessage(error));
        },
      },
    );
  }

  return (
    <Input
      inputMode="numeric"
      dir="ltr"
      value={text}
      disabled={save.isPending || !canWrite}
      title={canWrite ? undefined : "حد الطلب يتطلب صلاحية inventory:write"}
      aria-invalid={bad}
      aria-label="حد إعادة الطلب"
      onChange={(e) => {
        setText(e.target.value);
        setBad(false);
      }}
      onBlur={commit}
      onKeyDown={(e) => e.key === "Enter" && e.currentTarget.blur()}
      className={`num h-8 w-20 text-center text-xs ${bad ? "border-red-500" : ""}`}
    />
  );
}
