import { render } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { ContextLoss } from '@/world/ContextLoss';

const canvas = vi.hoisted(() => ({ element: null as unknown as HTMLCanvasElement }));
vi.mock('@react-three/fiber', () => ({
  useThree: (select: (state: unknown) => unknown) => select({ gl: { domElement: canvas.element } }),
}));

describe('a lost WebGL context (§9.11)', () => {
  it('is reported while the office is mounted, and not after it has left', () => {
    canvas.element = document.createElement('canvas');
    const onLost = vi.fn();
    const view = render(<ContextLoss onLost={onLost} />);

    canvas.element.dispatchEvent(new Event('webglcontextlost'));
    expect(onLost).toHaveBeenCalledTimes(1);

    view.unmount();
    canvas.element.dispatchEvent(new Event('webglcontextlost'));
    expect(onLost).toHaveBeenCalledTimes(1);
  });
});
