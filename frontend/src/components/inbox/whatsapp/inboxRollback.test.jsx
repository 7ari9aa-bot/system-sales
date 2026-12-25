import { readFileSync, existsSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

// HAMED ordered the inbox frontend rolled back to its pre-2026-12-25
// WhatsApp state (before PRs #539/#540/#541). Guard against those
// surfaces silently returning without his word.
describe('inbox frontend rollback guard', () => {
  it('exact-transfer test/surfaces stay removed', () => {
    expect(existsSync(new URL('./exactTransfer.test.jsx', import.meta.url))).toBe(false);
    const workspace = readFileSync(
      new URL('../../../pages/inbox/InboxWorkspace.jsx', import.meta.url),
      'utf8',
    );
    expect(workspace).not.toContain('wa-list-divider');
  });
});
