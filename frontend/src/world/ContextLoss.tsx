/**
 * Report a lost WebGL context (§9.11), but only while the office is mounted. React Three Fiber
 * gives up the context itself once a canvas has unmounted, so leaving the office fires the same
 * event as a fault; by then this listener is gone.
 */

import { useThree } from '@react-three/fiber';
import { useEffect } from 'react';

export function ContextLoss({ onLost }: { onLost: () => void }) {
  const canvas = useThree((state) => state.gl.domElement);
  useEffect(() => {
    canvas.addEventListener('webglcontextlost', onLost);
    return () => canvas.removeEventListener('webglcontextlost', onLost);
  }, [canvas, onLost]);
  return null;
}
