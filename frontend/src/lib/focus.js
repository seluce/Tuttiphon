// Keyboard focus in what covers the page (side sheet, year story).
const FOCUSABLE = 'a[href], button, input, select, textarea, summary, [tabindex]'

/** For keydown: Tab at the end of `box` goes on at its start (Shift+Tab the other way), from outside into it. */
export function keepFocus(e, box) {
  if (e.key !== 'Tab') return
  const items = [...box.querySelectorAll(FOCUSABLE)].filter((el) => !el.disabled && el.tabIndex >= 0 && el.getClientRects().length)
  if (!items.length) { e.preventDefault(); return }
  const first = items[0]
  const last = items.at(-1)
  const at = document.activeElement
  const outside = !box.contains(at)
  if (e.shiftKey && (outside || at === first || at === box)) { e.preventDefault(); last.focus() }
  else if (!e.shiftKey && (outside || at === last)) { e.preventDefault(); first.focus() }
}
