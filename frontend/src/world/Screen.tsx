/**
 * A data screen on a stand, turned to face the camera so that it reads from every side. It draws
 * what `paint` puts on a canvas, again whenever `paint` changes. SIGNALS_AGENT's board (§9.2) and
 * PIPELINE_AGENT's wall screen (pipeline screen plan §4) are screens.
 */

import { useThree } from '@react-three/fiber';
import { useEffect, useMemo } from 'react';
import { CanvasTexture, LinearFilter, NearestFilter, SRGBColorSpace } from 'three';

import type { FurnitureItem } from '@/domain/floorPlan';

import { Batch } from './Batch';
import { box, part } from './kit/parts';

export const SCREEN_WIDTH = 512;
export const SCREEN_HEIGHT = 320;
export const SCREEN_FONT = '"JetBrains Mono", ui-monospace, monospace';

/** Draws on the screen's canvas, over its cleared and framed background. */
export type Paint = (context: CanvasRenderingContext2D) => void;

function draw(canvas: HTMLCanvasElement, paint: Paint): void {
  const context = canvas.getContext('2d');
  if (context === null) return;
  context.fillStyle = '#0b1a14';
  context.fillRect(0, 0, SCREEN_WIDTH, SCREEN_HEIGHT);
  context.strokeStyle = '#1f4d3a';
  context.lineWidth = 6;
  context.strokeRect(3, 3, SCREEN_WIDTH - 6, SCREEN_HEIGHT - 6);
  context.textBaseline = 'middle';
  context.textAlign = 'left';
  paint(context);
}

/** One word in the middle: why the screen has nothing to show. */
export function paintWord(context: CanvasRenderingContext2D, word: string): void {
  context.fillStyle = '#7dffa8';
  context.font = `40px ${SCREEN_FONT}`;
  context.textAlign = 'center';
  context.fillText(word, SCREEN_WIDTH / 2, SCREEN_HEIGHT / 2);
}

const SCREEN = { width: 2.5, height: 1.56, centre: 1.78 } as const;

const FRAME = [
  box('#1d2027', [SCREEN.width + 0.14, SCREEN.height + 0.14, 0.08], [0, SCREEN.centre, 0]),
  box('#2b2f37', [0.1, 1.0, 0.1], [-0.8, 0.5, -0.02]),
  box('#2b2f37', [0.1, 1.0, 0.1], [0.8, 0.5, -0.02]),
  part('cylinder', '#2b2f37', [0.5, 0.04, 0.5], [-0.8, 0.02, 0]),
  part('cylinder', '#2b2f37', [0.5, 0.04, 0.5], [0.8, 0.02, 0]),
];

export function Screen({
  item,
  paint,
  yaw,
  pixel,
}: {
  item: FurnitureItem;
  /** Keep it stable between renders: a new one redraws the screen. */
  paint: Paint;
  yaw: number;
  pixel: boolean;
}) {
  const invalidate = useThree((state) => state.invalidate);
  const canvas = useMemo(() => {
    const element = document.createElement('canvas');
    element.width = SCREEN_WIDTH;
    element.height = SCREEN_HEIGHT;
    return element;
  }, []);
  const texture = useMemo(() => {
    const map = new CanvasTexture(canvas);
    map.colorSpace = SRGBColorSpace;
    map.generateMipmaps = false;
    return map;
  }, [canvas]);

  useEffect(() => {
    let live = true;
    const repaint = () => {
      if (!live) return;
      draw(canvas, paint);
      texture.needsUpdate = true;
      invalidate();
    };
    repaint();
    // Draw again once the monospace face has loaded, if it had not yet.
    void document.fonts.load(`22px ${SCREEN_FONT}`).then(repaint, () => undefined);
    return () => {
      live = false;
    };
  }, [paint, canvas, texture, invalidate]);

  useEffect(() => {
    texture.magFilter = pixel ? NearestFilter : LinearFilter;
    texture.minFilter = pixel ? NearestFilter : LinearFilter;
    texture.needsUpdate = true;
    invalidate();
  }, [pixel, texture, invalidate]);

  useEffect(() => () => texture.dispose(), [texture]);

  return (
    <group position={[item.x, 0, item.z]} rotation={[0, (yaw * Math.PI) / 180, 0]}>
      <Batch parts={FRAME} />
      <mesh position={[0, SCREEN.centre, 0.045]}>
        <planeGeometry args={[SCREEN.width, SCREEN.height]} />
        <meshBasicMaterial map={texture} toneMapped={false} />
      </mesh>
    </group>
  );
}
