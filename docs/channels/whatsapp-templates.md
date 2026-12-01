# WhatsApp message templates — the shapes we build, and Meta's own rules for each

The single place that talks to Meta about templates is
`backend/app/modules/conversations/gateway/whatsapp_templates.py`; the lifecycle (draft, review,
rejection, resubmit) stays in `backend/app/modules/conversations/templates.py`. Every limit below
is refused **before** a request is spent, because Meta's rejection for a malformed template is a
review outcome, not a fixable error.

## What is built

| Shape | Meta source page | Notes |
|---|---|---|
| Plain text template | `templates/components` | body <= 1024 chars, header text <= 60, footer <= 60 |
| Media header | `templates/components` | IMAGE / VIDEO / GIF / DOCUMENT, header handle |
| Location header | `templates/components` | UTILITY or MARKETING only |
| Media card carousel | `templates/marketing-templates/media-card-carousel-templates` | 2 to 10 cards, every card needs a body, at most 2 buttons per card |
| Limited-time offer | `templates/marketing-templates/limited-time-offer-templates` | MARKETING only, no footer |
| OTP / authentication | `templates/authentication-templates/authentication-templates` | body and button written by Meta; `COPY_CODE`, `ONE_TAP`, `ZERO_TAP`; expiry 1 to 90 minutes |
| Buttons | `templates/components` | 10 total; up to 10 quick reply, 2 URL, 1 phone, 1 copy-code, 1 voice call, 1 catalog (MARKETING only) |
| Call permission request | `templates/marketing-templates/call-permission-request-message-template` | see below |

## Call permission request

Meta's page (read 2026-11-30) states three limitations, all enforced in `build_components`:

* only a `MARKETING` or `UTILITY` template may carry the component;
* the body is required and may not be empty;
* the component cannot sit beside another interactive component (no buttons, no carousel, no
  limited-time offer, no OTP body).

The component itself is Meta's own spelling and carries no fields:

```json
{ "type": "call_permission_request" }
```

It is appended right after the `BODY` component, which is the order Meta's own create example
uses. A header and a footer **are** allowed on a template (they are not interactive); Meta's
"Obtain user call permissions" page says a free-form permission request supports neither, and a
template supports both.

The flag travels as `call_permission_request` on `POST /templates` (`TemplateUpsertRequest` to
`TemplateInput` to `build_components`), so the refusal happens while the owner is still editing.

### What this does not do

* **Sending is not rate-limited by us.** Meta allows one permission request per 24 hours and two
  within 7 days per recipient, and a request expires 7 days after delivery (or when a newer
  request replaces it). Nothing in the send path counts those requests yet, so Meta is the one who
  will refuse the next one. This is an open item, not a hidden behaviour.
* **The grant is not stored.** Permission arrives from WhatsApp's own client and from the
  business profile, not as a webhook we consume; we do not model "this customer allowed calls".
  Calling itself stays `region_restricted` in `whatsapp_roadmap.ROADMAP["calls"]`.
* **The FLOW button inside a template** stays unbuilt: Meta's components page does not document a
  button of that shape, and inventing one would be a guess.

## Tests

* `backend/tests/test_whatsapp_call_permission_template.py` — the component shape, the three
  limitations, header/footer still allowed, the service and the route carrying the flag.
* `backend/tests/test_whatsapp_flows.py`, `test_whatsapp_interactive.py`,
  `test_template_lifecycle.py`, `test_template_language_consistency.py` — the other shapes and the
  lifecycle.
