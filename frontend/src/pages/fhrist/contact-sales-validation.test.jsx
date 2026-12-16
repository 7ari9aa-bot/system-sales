// Round-2 BLOCK-2: contact-sales validation error is set but never shown.
// onSubmit calls setError(...) and returns with status still 'idle', while
// the only error render was gated on status === 'error' — an invalid email
// produced zero feedback and the submit appeared dead.
//
// Rebase note: ContactSales delegates its form to the shared IntakeForm
// now, so the behaviour this test pins lives in IntakeForm.jsx — the test
// reads that file instead of ContactSales.jsx. The assertions are the
// same behaviour (error rendered whenever set; Arabic email validation
// before posting); only the error markup carries the shared form's
// .form-error class, which index.css styles.
import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'

const src = readFileSync(new URL('../../components/fihrist/IntakeForm.jsx', import.meta.url), 'utf8')

describe('contact-sales shows validation errors', () => {
  it('renders the error whenever it is set, not only on fetch failure', () => {
    expect(src).toContain('{error && <p role="alert" id="intake-error" className="form-error">{error}</p>}')
    expect(src).not.toContain("{status === 'error' && <p role=\"alert\">}")
  })

  it('still validates with an Arabic message before posting', () => {
    expect(src).toContain("أدخل بريدًا مهنيًا صحيحًا")
    expect(src).toContain("if (!/^[^\\s@]+@[^\\s@]+\\.[^\\s@]+$/.test(email.trim()))")
  })
})
