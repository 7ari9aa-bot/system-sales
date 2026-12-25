// Where a right-click menu opens: at the cursor, like WhatsApp, flipped and
// clamped so the whole card (reaction pill above the action list on a
// message) stays inside the viewport instead of clipping at an edge.
export function contextMenuPosition({ x, y, width, height, viewportWidth, viewportHeight, margin = 8 }) {
  const maxLeft = Math.max(margin, viewportWidth - width - margin);
  const maxTop = Math.max(margin, viewportHeight - height - margin);
  return {
    left: Math.min(Math.max(margin, x), maxLeft),
    top: Math.min(Math.max(margin, y), maxTop),
  };
}
