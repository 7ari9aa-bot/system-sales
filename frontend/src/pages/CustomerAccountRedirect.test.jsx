// @vitest-environment jsdom
/**
 * Old /customers/account links land in the customer profile inside
 * /customers (the account lives there now), keeping the customer when
 * the link names one.
 */
import React from "react";
import { expect, test } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import CustomerAccountRedirect from "./CustomerAccountRedirect";

function LocationProbe() {
  const location = useLocation();
  return <div data-testid="location">{location.pathname + location.search}</div>;
}

function renderAt(url) {
  cleanup();
  return render(
    <MemoryRouter initialEntries={[url]}>
      <Routes>
        <Route path="/customers/account" element={<CustomerAccountRedirect />} />
        <Route path="/customers" element={<LocationProbe />} />
      </Routes>
    </MemoryRouter>,
  );
}

test("with a customer, the old account address opens that profile", async () => {
  renderAt("/customers/account?customer=c-9");
  expect((await screen.findByTestId("location")).textContent).toBe("/customers?customer=c-9");
});

test("without a customer, it lands on the customers list", async () => {
  renderAt("/customers/account");
  expect((await screen.findByTestId("location")).textContent).toBe("/customers");
});
