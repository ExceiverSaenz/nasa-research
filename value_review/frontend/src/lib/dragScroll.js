// Drag with the mouse to scroll a box (the Validate list of features). The pointer must move a few pixels before it
// counts as a drag, so a plain click still opens the link under it; after a drag the click is swallowed. Touch and the
// wheel scroll the box by themselves, so only the mouse is handled here.
const THRESHOLD = 4;

export function dragScroll() {
  let start = null;       // {id, y, top, moved}
  let dragged = false;    // a drag just ended: the click that follows is not a click

  return {
    down(e) {
      if (e.pointerType !== 'mouse' || e.button !== 0) return;
      start = { id: e.pointerId, y: e.clientY, top: e.currentTarget.scrollTop, moved: false };
    },
    move(e) {
      if (!start || e.pointerId !== start.id) return;
      const dy = e.clientY - start.y;
      if (!start.moved) {
        if (Math.abs(dy) < THRESHOLD) return;
        start.moved = true;
        try { e.currentTarget.setPointerCapture(e.pointerId); } catch { /* the click is swallowed anyway */ }
      }
      e.currentTarget.scrollTop = start.top - dy;
    },
    up(e) {
      if (start && start.moved) {
        dragged = true;
        setTimeout(() => { dragged = false; }, 0);
        try { e.currentTarget.releasePointerCapture(start.id); } catch { /* already released */ }
      }
      start = null;
    },
    cancel() { start = null; },
    clickCapture(e) {
      if (dragged) { e.preventDefault(); e.stopPropagation(); }
    },
  };
}
