// apps/web/src/lib/coordinateTransforms.ts
import type { Rect } from './types'

export interface ScreenRect {
  left: number
  top: number
  width: number
  height: number
}

/**
 * Transforms canonical PDF bounding rects [x0, top, x1, bottom] (unrotated points, top-left origin)
 * into screen viewport pixel coordinates based on the active viewport rotation and scale.
 */
export function toScreenRect(
  rect: Rect,
  pageWidth: number,
  pageHeight: number,
  rotation: 0 | 90 | 180 | 270,
  scale: number
): ScreenRect {
  const [x0, y0, x1, y1] = rect

  switch (rotation) {
    case 90:
      // Clockwise 90°: x' = pageHeight - y, y' = x
      return {
        left: (pageHeight - y1) * scale,
        top: x0 * scale,
        width: (y1 - y0) * scale,
        height: (x1 - x0) * scale,
      }
    case 180:
      // Clockwise 180°: x' = pageWidth - x, y' = pageHeight - y
      return {
        left: (pageWidth - x1) * scale,
        top: (pageHeight - y1) * scale,
        width: (x1 - x0) * scale,
        height: (y1 - y0) * scale,
      }
    case 270:
      // Clockwise 270°: x' = y, y' = pageWidth - x
      return {
        left: y0 * scale,
        top: (pageWidth - x1) * scale,
        width: (y1 - y0) * scale,
        height: (x1 - x0) * scale,
      }
    case 0:
    default:
      return {
        left: x0 * scale,
        top: y0 * scale,
        width: (x1 - x0) * scale,
        height: (y1 - y0) * scale,
      }
  }
}