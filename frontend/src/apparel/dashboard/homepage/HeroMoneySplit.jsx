import React from "react";

/**
 * Hero basis, stated honestly: headline is tenant-currency money
 * taken (till invoices + captured payments, a capture may be a
 * deposit); kinds and other currencies are named beside it, never
 * converted or folded in.
 */
export default function HeroMoneySplit({ today, currency, money, t }) {
  return (
    <>
      <p className="hp-d-note">{t("home.command.hero.basisKinds")}</p>
      {today.kinds ? (
        <div className="hp-d-chips">
          <span>{t("home.command.hero.tillGross")} <b className="num">{money(today.kinds.till_gross)}</b></span>
          <span>{t("home.command.hero.capturedGross")} <b className="num">{money(today.kinds.captured_gross)}</b></span>
          <span>{t("home.command.hero.tillRefunded")} <b className="num">−{money(today.kinds.till_refunded)}</b></span>
          <span>{t("home.command.hero.capturedRefunded")} <b className="num">−{money(today.kinds.captured_refunded)}</b></span>
        </div>
      ) : null}
      {(today.by_currency || []).filter((row) => row.currency !== currency).length > 0 ? (
        <div className="hp-d-chips">
          <span>{t("home.command.hero.otherCurrencies")}</span>
          {(today.by_currency || [])
            .filter((row) => row.currency !== currency)
            .map((row) => (
              <span key={row.currency}>
                <bdi>{row.currency}</bdi> <b className="num">{row.net}</b>
              </span>
            ))}
        </div>
      ) : null}
    </>
  );
}
