import { describe, expect, it } from "vitest";

import {
  normalizePointer,
  resolveCharacterMotion,
  resolveStageMotion,
} from "./authSceneMotion";

describe("authSceneMotion", () => {
  it("normalizes pointer coordinates into a clamped -1 to 1 range", () => {
    expect(normalizePointer(-100, 2000, 1440, 900)).toEqual({
      x: -1,
      y: 1,
    });
    expect(normalizePointer(720, 450, 1440, 900)).toEqual({
      x: 0,
      y: 0,
    });
  });

  it("moves stage and character bodies to the right when the cursor is on the right", () => {
    const pointer = normalizePointer(1440, 450, 1440, 900);
    const stage = resolveStageMotion(pointer);
    const motion = resolveCharacterMotion(pointer, {
      bodyShiftX: 34,
      bodyShiftY: 12,
      pupilTravelX: 12,
      pupilTravelY: 9,
      stretchY: 0.08,
      squashX: 0.05,
      rotateDeg: 3.5,
    });

    expect(stage.offsetY).toBeGreaterThan(40);
    expect(stage.shiftX).toBeGreaterThan(0);
    expect(motion.shiftX).toBeGreaterThan(0);
    expect(motion.pupilX).toBeGreaterThan(0);
    expect(motion.rotateDeg).toBeGreaterThan(0);
    expect(motion.scaleY).toBeGreaterThan(1);
  });

  it("lets characters look upward when the cursor is near the top edge", () => {
    const pointer = normalizePointer(720, 0, 1440, 900);
    const motion = resolveCharacterMotion(pointer, {
      bodyShiftX: 20,
      bodyShiftY: 10,
      pupilTravelX: 10,
      pupilTravelY: 10,
      stretchY: 0.06,
      squashX: 0.04,
      rotateDeg: 2,
    });

    expect(motion.shiftY).toBe(0);
    expect(motion.pupilY).toBeLessThan(0);
  });
});
