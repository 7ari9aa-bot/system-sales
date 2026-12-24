import { Navigate, useSearchParams } from "react-router-dom";

/**
 * The customer account (دين/عربون) lives inside the customer profile now
 * (HAMED, 2026-12-23): clicking a customer's name in /customers opens
 * their record on the account. Old /customers/account links land in that
 * same profile when they name a customer, else on the customers list.
 */
export default function CustomerAccountRedirect() {
  const [searchParams] = useSearchParams();
  const customer = searchParams.get("customer");
  return (
    <Navigate
      to={customer ? `/customers?customer=${encodeURIComponent(customer)}` : "/customers"}
      replace
    />
  );
}
