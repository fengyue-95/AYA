export type PointerVector = {
  x: number;
  y: number;
};

export type StageMotion = {
  shiftX: number;
  shiftY: number;
  offsetY: number;
};

export type CharacterMotionConfig = {
  bodyShiftX: number;
  bodyShiftY: number;
  pupilTravelX: number;
  pupilTravelY: number;
  stretchY: number;
  squashX: number;
  rotateDeg: number;
};

export type CharacterMotion = {
  shiftX: number;
  shiftY: number;
  pupilX: number;
  pupilY: number;
  scaleX: number;
  scaleY: number;
  rotateDeg: number;
};

const clamp = (value: number, min: number, max: number) => {
  if (value < min) {
    return min;
  }
  if (value > max) {
    return max;
  }
  return value;
};

export function normalizePointer(
  clientX: number,
  clientY: number,
  viewportWidth: number,
  viewportHeight: number,
): PointerVector {
  const width = Math.max(1, Number(viewportWidth) || 1);
  const height = Math.max(1, Number(viewportHeight) || 1);
  const x = clamp((Number(clientX) / width) * 2 - 1, -1, 1);
  const y = clamp((Number(clientY) / height) * 2 - 1, -1, 1);
  return {
    x: Number(x.toFixed(4)),
    y: Number(y.toFixed(4)),
  };
}

export function resolveStageMotion(pointer: PointerVector): StageMotion {
  const x = clamp(pointer.x, -1, 1);
  const y = clamp(pointer.y, -1, 1);
  return {
    shiftX: Number((x * 24).toFixed(3)),
    shiftY: Number((y * 12).toFixed(3)),
    offsetY: 58,
  };
}

export function resolveCharacterMotion(
  pointer: PointerVector,
  config: CharacterMotionConfig,
): CharacterMotion {
  const x = clamp(pointer.x, -1, 1);
  const y = clamp(pointer.y, -1, 1);
  const forwardBias = x >= 0 ? 1.18 : 0.94;
  const intensity = Math.max(Math.abs(x), Math.abs(y));

  const shiftX = x * config.bodyShiftX * forwardBias;
  const pupilX = x * config.pupilTravelX;
  const pupilY = y * config.pupilTravelY;
  const scaleY = 1 + Math.abs(x) * config.stretchY + Math.abs(y) * config.stretchY * 0.45;
  const scaleX = 1 - Math.abs(x) * config.squashX + Math.abs(y) * config.squashX * 0.18;
  const rotateDeg = x * config.rotateDeg + y * config.rotateDeg * 0.22;

  return {
    shiftX: Number(shiftX.toFixed(3)),
    shiftY: 0,
    pupilX: Number(pupilX.toFixed(3)),
    pupilY: Number(pupilY.toFixed(3)),
    scaleX: Number(Math.max(0.88, scaleX).toFixed(4)),
    scaleY: Number((scaleY + intensity * 0.01).toFixed(4)),
    rotateDeg: Number(rotateDeg.toFixed(3)),
  };
}
