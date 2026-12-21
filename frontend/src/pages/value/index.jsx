import React from "react";
import { Navigate, Route, Routes } from "react-router-dom";
import StoreCredit from "./StoreCredit";
import GiftCards from "./GiftCards";
import LoyaltyRfm from "./LoyaltyRfm";
import ConsentCentre from "./ConsentCentre";

/**
 * One lazy entry for the four customer-value pages: each function keeps
 * its own independent page and route, but the initial bundle carries a
 * single lazy import and a single route instead of four of each (the
 * landing bundle budget is measured on that initial set).
 */
export default function CustomerValuePages() {
  return (
    <Routes>
      <Route path="credit" element={<StoreCredit />} />
      <Route path="gift" element={<GiftCards />} />
      <Route path="loyalty" element={<LoyaltyRfm />} />
      <Route path="consents" element={<ConsentCentre />} />
      <Route path="*" element={<Navigate to="/value/credit" replace />} />
    </Routes>
  );
}
