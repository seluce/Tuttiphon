<!--
  The surface of the sound map: every song a dot in the colour of its music world. Move with the mouse or a finger,
  zoom with the wheel, two fingers or the buttons. A tap on a dot: onpick(i); the mouse shows the song under it.
  lasso: a line drawn around songs marks them – onlasso([indices]) (the line stays until the next one).
  bright: flags per dot (Uint8Array) – the others are drawn faint; ring: one dot with a ring (a song from the search);
  line: the drawn line in map units (bindable – null removes it). bands: names for points.band.
  fit(x0, y0, x1, y1): zoom onto a part (map units); reset(): the whole map.
-->
<script>
  import { onMount } from 'svelte'
  import Icon from '../../components/Icon.svelte'
  import { buckets, nearest, inside } from '../../lib/soundmap.js'
  import { t } from '../../lib/i18n.svelte.js'

  let { points, bands, scale, colors, none, bright = null, ring = -1, lasso = false, line = $bindable(null), onpick, onlasso } = $props()

  let box = $state(), canvas = $state()
  let w = $state(0), h = $state(0)
  let tip = $state(null)   // { i, left, top } – the song under the mouse
  let view = { s: 1, x: 0, y: 0 }   // screen = map · s + (x, y)
  let moved = false   // the user moved the map – a new size of the page keeps the view then
  let drawing = null   // the line being drawn (screen points)
  let frame = 0

  const xs = $derived(points.x), ys = $derived(points.y)
  const grid = $derived(buckets(points.x, points.y, scale))
  // dots per colour, drawn group by group (fewer changes of the colour)
  const groups = $derived.by(() => {
    const by = new Map()
    points.world.forEach((g, i) => { if (!by.has(g)) by.set(g, []); by.get(g).push(i) })
    return [...by.entries()]
  })

  // the part of the surface that holds dots – the whole map fills the box with it
  const bounds = $derived.by(() => {
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity
    for (let i = 0; i < xs.length; i++) {
      x0 = Math.min(x0, xs[i]); x1 = Math.max(x1, xs[i]); y0 = Math.min(y0, ys[i]); y1 = Math.max(y1, ys[i])
    }
    return xs.length ? [x0, y0, x1, y1] : [0, 0, scale, scale]
  })
  const PAD = 14   // pixels free around a part zoomed onto
  const scaleFor = (x0, y0, x1, y1) => Math.min((w - 2 * PAD) / Math.max(1, x1 - x0), (h - 2 * PAD) / Math.max(1, y1 - y0))
  const fitScale = () => scaleFor(...bounds)
  const clampScale = (s) => Math.max(fitScale() * 0.8, Math.min(fitScale() * 60, s))
  const centreOn = (x0, y0, x1, y1, s) => ({ s, x: w / 2 - ((x0 + x1) / 2) * s, y: h / 2 - ((y0 + y1) / 2) * s })

  export function reset() {
    moved = false
    view = centreOn(...bounds, fitScale())
    request()
  }

  export function fit(x0, y0, x1, y1) {
    view = centreOn(x0, y0, x1, y1, Math.min(fitScale() * 10, clampScale(scaleFor(x0, y0, x1, y1) * 0.85)))
    moved = true
    request()
  }

  function zoomAt(px, py, k) {
    const s = clampScale(view.s * k)
    view = { s, x: px - ((px - view.x) / view.s) * s, y: py - ((py - view.y) / view.s) * s }
    moved = true
    tip = null
    request()
  }

  function request() {
    if (!frame) frame = requestAnimationFrame(draw)
  }

  function draw() {
    frame = 0
    if (!canvas || !w || !h) return
    const dpr = window.devicePixelRatio || 1
    if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) {
      canvas.width = Math.round(w * dpr)
      canvas.height = Math.round(h * dpr)
    }
    const ctx = canvas.getContext('2d')
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
    ctx.clearRect(0, 0, w, h)
    const { s, x: ox, y: oy } = view
    const r = Math.max(1.3, Math.min(4.5, 1.3 * Math.sqrt(s / fitScale())))
    const round = r > 2.2
    for (const pass of bright ? [0, 1] : [1]) {
      ctx.globalAlpha = pass ? 1 : 0.12
      for (const [g, list] of groups) {
        ctx.fillStyle = g < 0 ? none : colors[g] || none
        if (round) ctx.beginPath()
        for (const i of list) {
          if (bright && (bright[i] ? 1 : 0) !== pass) continue
          const px = xs[i] * s + ox, py = ys[i] * s + oy
          if (px < -r || py < -r || px > w + r || py > h + r) continue
          if (round) { ctx.moveTo(px + r, py); ctx.arc(px, py, r, 0, 2 * Math.PI) }
          else ctx.fillRect(px - r, py - r, 2 * r, 2 * r)
        }
        if (round) ctx.fill()
      }
    }
    ctx.globalAlpha = 1
    const accent = getComputedStyle(box).getPropertyValue('--accent').trim() || '#8b5cf6'
    if (ring >= 0) {
      ctx.strokeStyle = accent
      ctx.lineWidth = 2.5
      ctx.beginPath()
      ctx.arc(xs[ring] * s + ox, ys[ring] * s + oy, r + 8, 0, 2 * Math.PI)
      ctx.stroke()
    }
    const path = drawing || (line && line.map(([x, y]) => [x * s + ox, y * s + oy]))
    if (path && path.length > 1) {
      ctx.strokeStyle = accent
      ctx.lineWidth = 2
      ctx.setLineDash([6, 5])
      ctx.beginPath()
      path.forEach(([x, y], k) => (k ? ctx.lineTo(x, y) : ctx.moveTo(x, y)))
      if (!drawing) ctx.closePath()
      ctx.stroke()
      ctx.setLineDash([])
    }
  }

  // ------------------------------------------------------------------ pointer: move, two fingers, tap, line
  const pointers = new Map()
  let down = null   // { x, y, vx, vy, moved }
  let pinch = null
  const at = (e) => {
    const rect = canvas.getBoundingClientRect()
    return { x: e.clientX - rect.left, y: e.clientY - rect.top }
  }
  const mapAt = (p) => [(p.x - view.x) / view.s, (p.y - view.y) / view.s]

  function pointerdown(e) {
    canvas.setPointerCapture(e.pointerId)
    const p = at(e)
    pointers.set(e.pointerId, p)
    tip = null
    if (pointers.size === 1) {
      down = { ...p, vx: view.x, vy: view.y, moved: false }
      drawing = lasso ? [[p.x, p.y]] : null
    } else if (pointers.size === 2) {
      down = null
      drawing = null
      const [a, b] = [...pointers.values()]
      pinch = { d: Math.hypot(a.x - b.x, a.y - b.y) || 1, cx: (a.x + b.x) / 2, cy: (a.y + b.y) / 2, ...view }
      request()
    }
  }

  function pointermove(e) {
    const p = at(e)
    if (!pointers.has(e.pointerId)) {
      if (e.pointerType === 'mouse') hover(p)
      return
    }
    pointers.set(e.pointerId, p)
    if (pinch && pointers.size >= 2) {
      const [a, b] = [...pointers.values()]
      const s = clampScale(pinch.s * (Math.hypot(a.x - b.x, a.y - b.y) / pinch.d))
      const cx = (a.x + b.x) / 2, cy = (a.y + b.y) / 2
      view = { s, x: cx - ((pinch.cx - pinch.x) / pinch.s) * s, y: cy - ((pinch.cy - pinch.y) / pinch.s) * s }
      moved = true
      request()
    } else if (down) {
      if (Math.hypot(p.x - down.x, p.y - down.y) > 6) down.moved = true
      if (drawing) {
        drawing.push([p.x, p.y])
        request()
      } else if (down.moved) {
        view = { ...view, x: down.vx + p.x - down.x, y: down.vy + p.y - down.y }
        moved = true
        request()
      }
    }
  }

  function pointerup(e) {
    const p = at(e)
    pointers.delete(e.pointerId)
    if (pinch) {
      if (pointers.size < 2) pinch = null
      if (pointers.size === 1) {   // one finger stays: it moves the map from here
        const q = [...pointers.values()][0]
        down = { ...q, vx: view.x, vy: view.y, moved: true }
      }
      return
    }
    if (!down) return
    if (drawing && down.moved && drawing.length > 4) {
      const mapped = drawing.map(([x, y]) => mapAt({ x, y }))
      line = mapped
      onlasso?.(inside(mapped, xs, ys))
    } else if (!down.moved && e.type === 'pointerup') {
      const i = pick(p, e.pointerType === 'mouse' ? 10 : 18)
      if (i >= 0) onpick?.(i)
    }
    down = null
    drawing = null
    request()
  }

  /** The dot under the screen point p within r pixels (bright ones only when some are faint), or -1. */
  function pick(p, r) {
    const [x, y] = mapAt(p)
    return nearest(grid, xs, ys, x, y, r / view.s, bright ? (i) => !bright[i] : null)
  }

  function hover(p) {
    const i = pick(p, 9)
    tip = i < 0 ? null : { i, left: p.x, top: p.y }
  }

  onMount(() => {
    const wheel = (e) => {
      e.preventDefault()
      const p = at(e)
      zoomAt(p.x, p.y, Math.exp(-Math.max(-60, Math.min(60, e.deltaY)) * 0.004))
    }
    canvas.addEventListener('wheel', wheel, { passive: false })
    const ro = new ResizeObserver(() => {
      const nw = box.clientWidth, nh = box.clientHeight
      if (nw === w && nh === h) return
      const cx = (w / 2 - view.x) / view.s, cy = (h / 2 - view.y) / view.s
      w = nw
      h = nh
      if (!moved) reset()
      else { view = { ...view, x: w / 2 - cx * view.s, y: h / 2 - cy * view.s }; request() }
    })
    ro.observe(box)
    return () => { canvas.removeEventListener('wheel', wheel); ro.disconnect(); cancelAnimationFrame(frame) }
  })

  // a new state from the page (faint dots, ring, line, colours): draw again
  $effect(() => {
    void bright; void ring; void line; void colors; void groups
    request()
  })
</script>

<div class="map" bind:this={box}>
  <canvas bind:this={canvas} class:lasso role="img" aria-label={t('Sound map')}
    onpointerdown={pointerdown} onpointermove={pointermove} onpointerup={pointerup} onpointercancel={pointerup}
    onpointerleave={() => (tip = null)}></canvas>
  <div class="zoom">
    <button type="button" title={t('Zoom in')} aria-label={t('Zoom in')} onclick={() => zoomAt(w / 2, h / 2, 1.6)}><Icon name="plus" size={18} /></button>
    <button type="button" title={t('Zoom out')} aria-label={t('Zoom out')} onclick={() => zoomAt(w / 2, h / 2, 1 / 1.6)}>−</button>
    <button type="button" title={t('Whole map')} aria-label={t('Whole map')} onclick={reset}><Icon name="map" size={17} /></button>
  </div>
  {#if tip}
    <div class="tip" style:left="{tip.left}px" style:top="{tip.top}px">
      <b class="ell">{points.title[tip.i]}</b><span class="muted ell">{bands[points.band[tip.i]]}</span>
    </div>
  {/if}
</div>

<style>
  .map { position: relative; height: clamp(340px, calc(100dvh - 320px), 820px); border-radius: var(--radius-big); background: var(--surface); border: 1px solid var(--line); overflow: hidden; }
  canvas { display: block; width: 100%; height: 100%; touch-action: none; cursor: grab; }
  canvas:active { cursor: grabbing; }
  canvas.lasso { cursor: crosshair; }
  .zoom { position: absolute; top: 10px; right: 10px; display: grid; gap: 6px; }
  .zoom button { width: 36px; height: 36px; display: grid; place-items: center; border-radius: 10px; border: 1px solid var(--line-2); background: var(--surface-2); color: var(--text); cursor: pointer; font-size: 1.3rem; line-height: 1; box-shadow: var(--shadow-sm); }
  .zoom button:hover { border-color: var(--accent); }
  .tip { position: absolute; transform: translate(12px, -50%); pointer-events: none; display: grid; max-width: 260px; padding: 6px 10px; border-radius: 10px; background: var(--surface-2); border: 1px solid var(--line-2); box-shadow: var(--shadow-sm); font-size: .84rem; }
  @media (max-width: 900px) { .map { height: 62vh; border-radius: var(--radius-card); } }
</style>
