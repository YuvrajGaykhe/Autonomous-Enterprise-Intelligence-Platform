import '@testing-library/jest-dom/vitest';

import { cleanup, configure } from '@testing-library/react';
import { afterAll, afterEach, beforeAll, beforeEach } from 'vitest';

import { HIRED } from '@/domain/hiring';
import { NEW_HIRES } from '@/domain/roster';
import { TOUR_SEEN } from '@/domain/tour';
import { hiredKey, STORAGE_KEYS } from '@/lib/storage';
import { initialCamera, useCamera } from '@/state/camera';
import { directorClock, useDirector } from '@/state/director';
import { initialHiring, useHiring } from '@/state/hiring';
import { storedPreferences, usePreferences } from '@/state/preferences';
import { initialSession, useSession } from '@/state/session';
import { initialTour, useTour } from '@/state/tour';

import { server } from '../support/server';

// A page waits for several requests before it renders; give findBy and waitFor room on a loaded
// machine rather than fail on timing.
configure({ asyncUtilTimeout: 5000 });

beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
// Every test is a returning reader, who has seen the tour (F6) and met every agent (§9.13); the
// tour's and the ceremony's own tests clear this.
beforeEach(() => {
  window.localStorage.setItem(STORAGE_KEYS.tour, TOUR_SEEN);
  for (const agentId of NEW_HIRES) window.localStorage.setItem(hiredKey(agentId), HIRED);
});
afterEach(() => {
  cleanup();
  server.resetHandlers();
  // The session store and browser storage outlive a render; every test starts clean.
  useSession.setState(initialSession);
  useTour.setState(initialTour);
  useHiring.setState(initialHiring);
  useCamera.setState(initialCamera);
  useDirector.getState().end();
  useDirector.setState({ stamp: null });
  directorClock.now = () => performance.now();
  window.localStorage.clear();
  usePreferences.setState(storedPreferences());
});
afterAll(() => server.close());
