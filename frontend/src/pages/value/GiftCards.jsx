import React, { useCallback, useEffect, useState } from "react";
import { Copy } from "lucide-react";
import { PageHeader, SectionCard, Badge } from "@/components/dashboard/ui";
import { api } from "@/lib/api";
import {
  CustomerValueNav,
  ErrorNote,
  inputClass,
  merchantCurrency,
  moneyText,
  useAttemptKey,
  useL,
} from "./shared";

const STATUS = {
  active: ["سارية", "Active", "primary"],
  redeemed: ["استُبدلت بالكامل", "Fully redeemed", "muted"],
  void: ["ملغاة", "Void", "muted"],
  expired: ["منتهية", "Expired", "warning"],
};

/**
 * «بطاقات الهدايا» — prepaid cards. The code is shown once at issue
 * because only its hash is stored; a lost code cannot be re-read.
 */
export default function GiftCards() {
  const L = useL();
  const [cards, setCards] = useState([]);
  const [totalCards, setTotalCards] = useState(0);
  const [loadingMore, setLoadingMore] = useState(false);
  const [amount, setAmount] = useState("");
  const [recipientName, setRecipientName] = useState("");
  const [issuedCode, setIssuedCode] = useState("");
  const [copied, setCopied] = useState(false);
  const [checkCode, setCheckCode] = useState("");
  const [checked, setChecked] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [replayed, setReplayed] = useState(false);
  const [issueKey, rotateIssueKey] = useAttemptKey(JSON.stringify([amount, recipientName]));

  const load = useCallback(async () => {
    try {
      const data = await api("/customer-value/gift-cards?limit=200&offset=0");
      setCards(data.cards || []);
      setTotalCards(data.total_cards ?? (data.cards || []).length);
      setError("");
    } catch (e) {
      setError(e?.message || L("تعذّر تحميل بطاقات الهدايا.", "Could not load gift cards."));
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const loadMore = async () => {
    setLoadingMore(true);
    try {
      const data = await api(
        `/customer-value/gift-cards?limit=200&offset=${cards.length}`
      );
      setCards((prev) => [...prev, ...(data.cards || [])]);
      setTotalCards(data.total_cards ?? totalCards);
    } catch (e) {
      setError(e?.message || L("تعذّر تحميل المزيد من البطاقات.", "Could not load more cards."));
    } finally {
      setLoadingMore(false);
    }
  };

  const issue = async () => {
    if (!(Number(amount) > 0)) return;
    setBusy(true);
    try {
      const card = await api("/customer-value/gift-cards", {
        method: "POST",
        body: JSON.stringify({
          amount,
          currency: merchantCurrency(),
          recipient_name: recipientName.trim() || null,
          idempotency_key: issueKey,
        }),
      });
      rotateIssueKey();
      setIssuedCode(card.code || "");
      setReplayed(Boolean(card.replayed));
      setCopied(false);
      setAmount("");
      setRecipientName("");
      await load();
    } catch (e) {
      setError(e?.message || L("تعذّر إصدار البطاقة.", "Could not issue the card."));
    } finally {
      setBusy(false);
    }
  };

  const check = async () => {
    if (!checkCode.trim()) return;
    try {
      setChecked(
        await api("/customer-value/gift-cards/check", {
          method: "POST",
          body: JSON.stringify({ code: checkCode.trim() }),
        })
      );
      setError("");
    } catch (e) {
      setChecked(null);
      setError(e?.message || L("لم يُعثر على بطاقة بهذا الرمز.", "No card found for this code."));
    }
  };

  const [voidingId, setVoidingId] = useState(null);

  const voidCard = async (card) => {
    // Voiding destroys the remaining balance — never one click.
    const confirmed = window.confirm(
      card.status === "expired"
        ? L(
            `البطاقة المنتهية •••• ${card.code_last4} ما زالت تحمل ${moneyText(card.balance, card.currency)} التزامًا على المحل. إلغاؤها يُصفّر هذا الالتزام نهائيًا. هل تريد المتابعة؟`,
            `Expired card •••• ${card.code_last4} still carries ${moneyText(card.balance, card.currency)} of shop liability. Voiding zeroes that liability for good. Continue?`
          )
        : L(
            `إلغاء البطاقة •••• ${card.code_last4} يُتلف رصيدها المتبقي ${moneyText(card.balance, card.currency)} نهائيًا ولا يمكن التراجع عنه. هل تريد المتابعة؟`,
            `Voiding card •••• ${card.code_last4} destroys its remaining balance of ${moneyText(card.balance, card.currency)} for good and cannot be undone. Continue?`
          )
    );
    if (!confirmed) return;
    setVoidingId(card.id);
    try {
      await api(`/customer-value/gift-cards/${card.id}/void`, {
        method: "POST",
        body: JSON.stringify({ reason: L("أُلغيت من صفحة بطاقات الهدايا", "Voided from the gift cards page") }),
      });
      await load();
    } catch (e) {
      setError(e?.message || L("تعذّر إلغاء البطاقة.", "Could not void the card."));
    } finally {
      setVoidingId(null);
    }
  };

  return (
    <div className="flex w-full flex-col gap-3">
      <PageHeader
        title={L("بطاقات الهدايا", "Gift cards")}
        subtitle={L(
          "بطاقات مدفوعة مقدمًا تُستبدل جزئيًا أو كليًا. يظهر رمز البطاقة مرة واحدة عند إصدارها ولا يمكن استرجاعه بعد ذلك.",
          "Prepaid cards redeemed in part or in full. Issuing requires manager approval. The code is shown once at issue and cannot be retrieved afterwards."
        )}
      />
      <CustomerValueNav />
      <ErrorNote error={error} />

      {replayed && !issuedCode && (
        <SectionCard title={L("أُصدرت هذه البطاقة من قبل", "This card was already issued")}>
          <p className="text-[12.5px] leading-5 text-muted-foreground">
            {L(
              "هذه المحاولة مكررة، فلم تُصدر بطاقة ثانية. رمز البطاقة الأصلية لا يمكن استرجاعه؛ إن لم يصل إلى العميل فألغِ البطاقة وأصدر بطاقة جديدة.",
              "This attempt was a retry, so no second card was issued. The original code cannot be retrieved; if it never reached the customer, void the card and issue a new one."
            )}
          </p>
        </SectionCard>
      )}

      {issuedCode && (
        <SectionCard title={L("رمز البطاقة الجديدة", "New card code")}>
          <p className="text-[12.5px] leading-5 text-muted-foreground">
            {L(
              "انسخ الرمز الآن وسلّمه إلى العميل. لن يظهر مرة أخرى؛ إن فُقد فألغِ البطاقة وأصدر بطاقة جديدة.",
              "Copy the code now and give it to the customer. It will not be shown again; if lost, void the card and issue a new one."
            )}
          </p>
          <div className="mt-3 flex flex-col gap-2 sm:flex-row">
            <input readOnly value={issuedCode} dir="ltr" className={inputClass} aria-label={L("رمز البطاقة", "Card code")} />
            <button
              type="button"
              onClick={async () => {
                await navigator.clipboard.writeText(issuedCode);
                setCopied(true);
              }}
              className="inline-flex items-center justify-center gap-1.5 rounded-xl bg-primary px-4 py-2 text-[13px] font-semibold text-primary-foreground"
            >
              <Copy className="h-4 w-4" />
              {copied ? L("تم النسخ", "Copied") : L("نسخ الرمز", "Copy code")}
            </button>
          </div>
        </SectionCard>
      )}

      <SectionCard title={L("إصدار بطاقة هدية", "Issue a gift card")}>
        <div className="grid gap-3 sm:grid-cols-2">
          <label className="block text-[12.5px] font-medium">
            {L("القيمة", "Value")}
            <input type="number" min="0" step="0.01" value={amount} onChange={(e) => setAmount(e.target.value)} className={`${inputClass} mt-1.5`} />
          </label>
          <label className="block text-[12.5px] font-medium">
            {L("اسم المُهدى إليه (اختياري)", "Recipient name (optional)")}
            <input value={recipientName} maxLength={255} onChange={(e) => setRecipientName(e.target.value)} className={`${inputClass} mt-1.5`} />
          </label>
        </div>
        <button
          type="button"
          disabled={busy || !(Number(amount) > 0)}
          onClick={issue}
          className="mt-3 rounded-xl bg-primary px-4 py-2 text-[13px] font-semibold text-primary-foreground disabled:opacity-50"
        >
          {L("إصدار البطاقة", "Issue card")}
        </button>
      </SectionCard>

      <SectionCard title={L("الاستعلام عن رصيد بطاقة", "Check a card balance")}>
        <div className="flex flex-col gap-2 sm:flex-row">
          <input
            value={checkCode}
            onChange={(e) => setCheckCode(e.target.value)}
            dir="ltr"
            placeholder="XXXX-XXXX-XXXX-XXXX"
            aria-label={L("رمز البطاقة", "Card code")}
            className={inputClass}
          />
          <button
            type="button"
            onClick={check}
            className="rounded-xl border border-border bg-card px-4 py-2 text-[13px] font-semibold hover:border-primary"
          >
            {L("استعلام", "Check")}
          </button>
        </div>
        {checked && (
          <p className="mt-3 text-[13px]">
            {L("الرصيد المتبقي: ", "Remaining balance: ")}
            <strong className="tabular-nums">{moneyText(checked.balance, checked.currency)}</strong>
            {" — "}
            {L(...STATUS[checked.status].slice(0, 2))}
          </p>
        )}
      </SectionCard>

      <SectionCard title={L("البطاقات المصدرة", "Issued cards")}>
        {cards.length === 0 ? (
          <p className="text-[13px] text-muted-foreground">{L("لا توجد بطاقات هدايا بعد.", "No gift cards yet.")}</p>
        ) : (
          <ul className="flex flex-col divide-y divide-dashed divide-border">
            {cards.map((card) => (
              <li key={card.id} className="flex items-center gap-3 py-2.5 text-[13px]">
                <span className="font-mono" dir="ltr">•••• {card.code_last4}</span>
                <span className="min-w-0 flex-1 truncate text-muted-foreground">
                  {card.recipient_name || ""}
                </span>
                <Badge tone={STATUS[card.status][2]}>{L(...STATUS[card.status].slice(0, 2))}</Badge>
                <span className="font-semibold tabular-nums">
                  {moneyText(card.balance, card.currency)}
                </span>
                {(card.status === "active" || card.status === "expired") && (
                  <button
                    type="button"
                    disabled={voidingId !== null}
                    onClick={() => voidCard(card)}
                    className="rounded-lg border border-border px-2.5 py-1.5 text-[12.5px] font-medium hover:border-destructive hover:text-destructive disabled:opacity-50"
                  >
                    {voidingId === card.id ? L("جارٍ الإلغاء…", "Voiding…") : L("إلغاء", "Void")}
                  </button>
                )}
              </li>
            ))}
          </ul>
        )}
        {cards.length < totalCards && (
          <div className="mt-3 flex items-center gap-3">
            <p className="text-[12.5px] text-muted-foreground">
              {L(
                `يُعرض ${cards.length} من ${totalCards} بطاقة`,
                `Showing ${cards.length} of ${totalCards} cards`
              )}
            </p>
            <button
              type="button"
              disabled={loadingMore}
              onClick={loadMore}
              className="rounded-lg border border-border px-2.5 py-1.5 text-[12.5px] font-medium hover:border-primary disabled:opacity-50"
            >
              {loadingMore ? L("جارٍ التحميل…", "Loading…") : L("تحميل المزيد", "Load more")}
            </button>
          </div>
        )}
      </SectionCard>
    </div>
  );
}
