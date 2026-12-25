/**
 * Where a page opens (spec §8.1, §8.3). A customer's name far down the pipeline panel opens the
 * account, which must start at its top even when it needs no loading. jsdom lays nothing out, so
 * these tests set the scroll position themselves; `account.spec.ts` checks it in the browser.
 */

import { act, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import { OfficeDialog } from '@/office/OfficeDialog';

import { renderRoute } from '../support/render';

const page = document.documentElement;

afterEach(() => {
  page.scrollTop = 0;
});

describe('a Classic page', () => {
  it('starts at its top when a link opens it', async () => {
    const { router } = renderRoute('/classic/agents/pipeline?as_of=2026-09-18');
    page.scrollTop = 3000;

    await act(() => router.navigate('/classic/agents/account?as_of=2026-09-18&customer=CUST-007'));

    expect(page.scrollTop).toBe(0);
  });

  it('keeps the place when only its date or its customer changes', async () => {
    const { router } = renderRoute('/classic/agents/account?as_of=2026-09-18&customer=CUST-007');
    page.scrollTop = 3000;

    await act(() =>
      router.navigate('/classic/agents/account?as_of=2026-09-19&customer=CUST-007', {
        replace: true,
      }),
    );
    expect(page.scrollTop).toBe(3000);
    await act(() => router.navigate('/classic/agents/account?as_of=2026-09-19&customer=CUST-015'));
    expect(page.scrollTop).toBe(3000);
  });

  it('leaves the place to the browser on Back and Forward', async () => {
    const { router } = renderRoute('/classic/agents/pipeline?as_of=2026-09-18');
    await act(() => router.navigate('/classic/inbox?as_of=2026-09-18'));
    page.scrollTop = 3000;

    await act(() => router.navigate(-1));
    expect(page.scrollTop).toBe(3000);
    await act(() => router.navigate(1));
    expect(page.scrollTop).toBe(3000);
  });
});

describe("the office's drawer", () => {
  const dialog = (title: string, text: string) => (
    <OfficeDialog open title={title} variant="drawer" onClose={() => {}} returnFocus={() => null}>
      <p>{text}</p>
    </OfficeDialog>
  );
  /** The part of the drawer that scrolls. */
  const box = (text: string) => screen.getByText(text).parentElement as HTMLElement;

  it('starts at the top for a panel opened from another, and keeps the place within one', () => {
    const { rerender } = render(dialog('PIPELINE_AGENT', 'the pipeline'));
    box('the pipeline').scrollTop = 3000;

    rerender(dialog('PIPELINE_AGENT', 'the pipeline at another date'));
    expect(box('the pipeline at another date').scrollTop).toBe(3000);

    rerender(dialog('ACCOUNT_AGENT', 'an account'));
    expect(box('an account').scrollTop).toBe(0);
  });
});
