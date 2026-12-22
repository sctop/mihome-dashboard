/**
 * Universal 2x Retina PNG export & clipboard copy utility for ALL dashboard widgets
 * (both ECharts canvas charts and pure HTML/SVG cards such as KPI, Tariff, Health, and Quick Grid).
 *
 * Uses a 3-tier untainted pipeline:
 * 1. SVG <foreignObject> loaded via data:image/svg+xml URI (avoids Chromium blob:-URL canvas tainting)
 * 2. ECharts direct PNG dataURL composite (when provided for chart widgets)
 * 3. Pure Canvas 2D DOM-walker fallback (mathematically impossible to taint in any browser incl. Safari)
 */

const INLINE_STYLE_PROPS = [
  'box-sizing',
  'display',
  'position',
  'top',
  'right',
  'bottom',
  'left',
  'flex',
  'flex-direction',
  'flex-wrap',
  'flex-grow',
  'flex-shrink',
  'flex-basis',
  'align-items',
  'align-content',
  'align-self',
  'justify-content',
  'justify-items',
  'grid-template-columns',
  'grid-template-rows',
  'grid-column',
  'grid-row',
  'gap',
  'row-gap',
  'column-gap',
  'width',
  'min-width',
  'max-width',
  'height',
  'min-height',
  'max-height',
  'margin',
  'padding',
  'overflow',
  'overflow-x',
  'overflow-y',
  'background-color',
  'background-image',
  'color',
  'font-family',
  'font-size',
  'font-weight',
  'font-style',
  'font-variant-numeric',
  'line-height',
  'letter-spacing',
  'text-align',
  'text-decoration',
  'text-overflow',
  'white-space',
  'word-break',
  'border-top',
  'border-right',
  'border-bottom',
  'border-left',
  'border-radius',
  'box-shadow',
  'opacity',
  'transform',
  'vertical-align',
  'fill',
  'stroke',
  'stroke-width',
  'stroke-linecap',
  'stroke-linejoin',
] as const

export async function dataUrlToBlob(dataUrl: string): Promise<Blob> {
  const resp = await fetch(dataUrl)
  return resp.blob()
}

function loadImage(src: string): Promise<HTMLImageElement> {
  return new Promise((resolve, reject) => {
    const img = new Image()
    img.onload = () => resolve(img)
    img.onerror = (err) => reject(err)
    img.src = src
  })
}

function canvasToPngBlob(canvas: HTMLCanvasElement): Promise<Blob> {
  return new Promise((resolve, reject) => {
    try {
      canvas.toBlob((blob) => {
        if (blob) resolve(blob)
        else reject(new Error('生成 PNG 失败'))
      }, 'image/png')
    } catch (err) {
      reject(err)
    }
  })
}

function inlineCloneStyles(source: Element, clone: Element) {
  if (clone instanceof HTMLElement && clone.dataset.noCapture === 'true') {
    clone.remove()
    return
  }

  // Strip non-data external images or tags that could taint SVG rendering
  if (
    clone.tagName === 'SCRIPT' ||
    clone.tagName === 'LINK' ||
    clone.tagName === 'STYLE' ||
    clone.tagName === 'IFRAME'
  ) {
    clone.remove()
    return
  }

  if (clone instanceof HTMLImageElement) {
    const src = clone.getAttribute('src') || ''
    if (src && !src.startsWith('data:')) {
      clone.remove()
      return
    }
  }

  // Replace live <canvas> (e.g., ECharts) with a crisp raster data:URI <img> snapshot
  if (source instanceof HTMLCanvasElement && clone instanceof HTMLCanvasElement) {
    try {
      const img = document.createElement('img')
      img.src = source.toDataURL('image/png')
      const rect = source.getBoundingClientRect()
      img.style.width = `${rect.width || source.clientWidth}px`
      img.style.height = `${rect.height || source.clientHeight}px`
      img.style.display = 'block'
      clone.replaceWith(img)
    } catch {
      clone.remove()
    }
    return
  }

  const cs = window.getComputedStyle(source)
  if (clone instanceof HTMLElement || clone instanceof SVGElement) {
    for (const prop of INLINE_STYLE_PROPS) {
      const val = cs.getPropertyValue(prop)
      if (!val) continue
      // Never embed external url(...) inside SVG foreignObject
      if (prop === 'background-image' && /url\(/i.test(val) && !/url\(\s*['"]?data:/i.test(val)) {
        continue
      }
      if (val !== 'none' && val !== 'auto' && val !== 'normal') {
        clone.style.setProperty(prop, val)
      } else if (
        prop === 'display' ||
        prop === 'box-sizing' ||
        prop === 'overflow' ||
        prop === 'background-color'
      ) {
        clone.style.setProperty(prop, val)
      }
    }
  }

  const srcChildren = Array.from(source.children)
  const cloneChildren = Array.from(clone.children)
  for (let i = 0; i < srcChildren.length && i < cloneChildren.length; i++) {
    inlineCloneStyles(srcChildren[i], cloneChildren[i])
  }
}

function drawRoundedRectPath(
  ctx: CanvasRenderingContext2D,
  x: number,
  y: number,
  w: number,
  h: number,
  r: number,
) {
  const radius = Math.max(0, Math.min(r, w / 2, h / 2))
  ctx.beginPath()
  if (typeof ctx.roundRect === 'function') {
    ctx.roundRect(x, y, w, h, radius)
  } else {
    ctx.moveTo(x + radius, y)
    ctx.lineTo(x + w - radius, y)
    ctx.quadraticCurveTo(x + w, y, x + w, y + radius)
    ctx.lineTo(x + w, y + h - radius)
    ctx.quadraticCurveTo(x + w, y + h, x + w - radius, y + h)
    ctx.lineTo(x + radius, y + h)
    ctx.quadraticCurveTo(x, y + h, x, y + h - radius)
    ctx.lineTo(x, y + radius)
    ctx.quadraticCurveTo(x, y, x + radius, y)
  }
  ctx.closePath()
}

function isTransparentColor(color: string | null | undefined): boolean {
  if (!color || color === 'transparent' || color === 'none') return true
  if (color === 'rgba(0, 0, 0, 0)') return true
  const m = color.match(/rgba\(\s*\d+\s*,\s*\d+\s*,\s*\d+\s*,\s*([0-9.]+)\s*\)/i)
  return Boolean(m && Number(m[1]) === 0)
}

/**
 * Tier 1: Render cloned DOM via SVG <foreignObject> using a data: URI (NOT blob: URI).
 * In Chromium/Edge/Firefox, data:image/svg+xml avoids the SecurityError canvas taint
 * caused by URL.createObjectURL(svgBlob).
 */
async function renderViaSvgDataUri(
  el: HTMLElement,
  width: number,
  height: number,
  scale: number,
  backgroundColor: string,
): Promise<Blob> {
  const clone = el.cloneNode(true) as HTMLElement
  inlineCloneStyles(el, clone)
  clone.style.width = `${width}px`
  clone.style.height = `${height}px`
  clone.style.margin = '0'
  clone.style.boxSizing = 'border-box'
  clone.setAttribute('xmlns', 'http://www.w3.org/1999/xhtml')

  const serialized = new XMLSerializer().serializeToString(clone)
  const svg =
    `<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}" viewBox="0 0 ${width} ${height}">` +
    `<foreignObject width="100%" height="100%">${serialized}</foreignObject></svg>`

  const svgDataUrl = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`
  const img = await loadImage(svgDataUrl)

  const canvas = document.createElement('canvas')
  canvas.width = width * scale
  canvas.height = height * scale
  const ctx = canvas.getContext('2d')
  if (!ctx) throw new Error('无法创建画布上下文')

  ctx.fillStyle = backgroundColor
  ctx.fillRect(0, 0, canvas.width, canvas.height)
  ctx.scale(scale, scale)
  ctx.drawImage(img, 0, 0, width, height)

  return canvasToPngBlob(canvas)
}

/**
 * Tier 2: Composite card frame + title + ECharts dataURL PNG (guaranteed untainted).
 */
async function renderChartCardFallback(
  el: HTMLElement,
  width: number,
  height: number,
  scale: number,
  backgroundColor: string,
  chartDataUrl: string,
): Promise<Blob> {
  const canvas = document.createElement('canvas')
  canvas.width = width * scale
  canvas.height = height * scale
  const ctx = canvas.getContext('2d')
  if (!ctx) throw new Error('无法创建画布上下文')

  const isDark = backgroundColor.toLowerCase() === '#12161f'
  ctx.scale(scale, scale)
  ctx.fillStyle = backgroundColor
  ctx.fillRect(0, 0, width, height)

  const headerH = 34
  const titleEl = el.querySelector('span')
  const titleText = titleEl?.textContent?.trim() || ''
  if (titleText) {
    ctx.fillStyle = isDark ? '#E2E8F0' : '#334155'
    ctx.font = '600 12px -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif'
    ctx.textBaseline = 'middle'
    ctx.fillText(titleText, 14, headerH / 2)
    ctx.strokeStyle = isDark ? 'rgba(30, 38, 54, 0.9)' : 'rgba(226, 232, 240, 0.9)'
    ctx.lineWidth = 1
    ctx.beginPath()
    ctx.moveTo(0, headerH)
    ctx.lineTo(width, headerH)
    ctx.stroke()
  }

  const chartImg = await loadImage(chartDataUrl)
  const pad = 10
  const availW = Math.max(40, width - pad * 2)
  const availH = Math.max(40, height - headerH - pad * 2)
  const ratio = Math.min(availW / chartImg.naturalWidth, availH / chartImg.naturalHeight)
  const drawW = chartImg.naturalWidth * ratio
  const drawH = chartImg.naturalHeight * ratio
  const dx = pad + (availW - drawW) / 2
  const dy = headerH + pad + (availH - drawH) / 2
  ctx.drawImage(chartImg, dx, dy, drawW, drawH)

  return canvasToPngBlob(canvas)
}

/**
 * Tier 3: Pure Canvas 2D DOM-walker fallback (never uses foreignObject, so it can NEVER
 * taint the canvas in Safari/WebKit or any browser).
 */
async function renderDirectCanvasFallback(
  el: HTMLElement,
  width: number,
  height: number,
  scale: number,
  backgroundColor: string,
): Promise<Blob> {
  const rootRect = el.getBoundingClientRect()
  const canvas = document.createElement('canvas')
  canvas.width = width * scale
  canvas.height = height * scale
  const ctx = canvas.getContext('2d')
  if (!ctx) throw new Error('无法创建画布上下文')

  ctx.scale(scale, scale)
  ctx.fillStyle = backgroundColor
  ctx.fillRect(0, 0, width, height)

  const walk = (node: Element) => {
    if (node instanceof HTMLElement && node.dataset.noCapture === 'true') return
    const cs = window.getComputedStyle(node)
    if (cs.display === 'none' || cs.visibility === 'hidden' || Number(cs.opacity) === 0) return

    const r = node.getBoundingClientRect()
    const x = r.left - rootRect.left
    const y = r.top - rootRect.top
    const w = r.width
    const h = r.height
    if (w <= 0 || h <= 0) return

    ctx.save()
    ctx.globalAlpha = Number(cs.opacity || 1)

    const radius = parseFloat(cs.borderTopLeftRadius) || 0

    // Background fill
    if (node !== el && !isTransparentColor(cs.backgroundColor)) {
      drawRoundedRectPath(ctx, x, y, w, h, radius)
      ctx.fillStyle = cs.backgroundColor
      ctx.fill()
    }

    // Borders
    const bwTop = parseFloat(cs.borderTopWidth) || 0
    const bwBottom = parseFloat(cs.borderBottomWidth) || 0
    const bwLeft = parseFloat(cs.borderLeftWidth) || 0
    const bwRight = parseFloat(cs.borderRightWidth) || 0
    if (bwTop > 0 && bwTop === bwBottom && bwTop === bwLeft && bwTop === bwRight && !isTransparentColor(cs.borderTopColor)) {
      drawRoundedRectPath(ctx, x + bwTop / 2, y + bwTop / 2, w - bwTop, h - bwTop, radius)
      ctx.strokeStyle = cs.borderTopColor
      ctx.lineWidth = bwTop
      ctx.stroke()
    } else {
      if (bwBottom > 0 && !isTransparentColor(cs.borderBottomColor)) {
        ctx.strokeStyle = cs.borderBottomColor
        ctx.lineWidth = bwBottom
        ctx.beginPath()
        ctx.moveTo(x, y + h - bwBottom / 2)
        ctx.lineTo(x + w, y + h - bwBottom / 2)
        ctx.stroke()
      }
      if (bwTop > 0 && !isTransparentColor(cs.borderTopColor)) {
        ctx.strokeStyle = cs.borderTopColor
        ctx.lineWidth = bwTop
        ctx.beginPath()
        ctx.moveTo(x, y + bwTop / 2)
        ctx.lineTo(x + w, y + bwTop / 2)
        ctx.stroke()
      }
    }

    // Live <canvas> (e.g. ECharts)
    if (node instanceof HTMLCanvasElement) {
      try {
        ctx.drawImage(node, x, y, w, h)
      } catch {
        // ignore
      }
      ctx.restore()
      return
    }

    // Inline <svg> (SparklineMini <path> / Lucide icons / <polyline>)
    if (node instanceof SVGSVGElement) {
      const vb = (node.getAttribute('viewBox') || '').trim().split(/[\s,]+/).map(Number)
      const vbW = vb.length === 4 && vb[2] > 0 ? vb[2] : w
      const vbH = vb.length === 4 && vb[3] > 0 ? vb[3] : h
      const sx = w / vbW
      const sy = h / vbH

      const paths = node.querySelectorAll('path')
      paths.forEach((p) => {
        const d = p.getAttribute('d')
        if (!d || typeof Path2D === 'undefined') return
        const p2d = new Path2D(d)
        const stroke = p.getAttribute('stroke')
        const fill = p.getAttribute('fill')
        const sw = parseFloat(p.getAttribute('stroke-width') || '1.8')
        ctx.save()
        ctx.translate(x, y)
        ctx.scale(sx, sy)
        if (fill && fill !== 'none') {
          ctx.fillStyle = fill === 'currentColor' ? cs.color : fill
          ctx.fill(p2d)
        }
        if (stroke !== 'none') {
          ctx.strokeStyle = !stroke || stroke === 'currentColor' ? cs.color || '#FF6900' : stroke
          ctx.lineWidth = sw / Math.max(0.5, Math.min(sx, sy))
          ctx.lineJoin = 'round'
          ctx.lineCap = 'round'
          ctx.stroke(p2d)
        }
        ctx.restore()
      })

      const polylines = node.querySelectorAll('polyline')
      polylines.forEach((pl) => {
        const ptsRaw = (pl.getAttribute('points') || '').trim()
        if (!ptsRaw) return
        const coords = ptsRaw.split(/\s+/).map((pair) => pair.split(',').map(Number))
        if (coords.length < 2) return
        const stroke = pl.getAttribute('stroke') || cs.color || '#FF6900'
        const sw = parseFloat(pl.getAttribute('stroke-width') || '1.5')
        ctx.beginPath()
        coords.forEach(([px, py], idx) => {
          const cx = x + px * sx
          const cy = y + py * sy
          if (idx === 0) ctx.moveTo(cx, cy)
          else ctx.lineTo(cx, cy)
        })
        ctx.strokeStyle = stroke === 'currentColor' ? cs.color : stroke
        ctx.lineWidth = sw
        ctx.lineJoin = 'round'
        ctx.lineCap = 'round'
        ctx.stroke()
      })
      ctx.restore()
      return
    }

    // Direct text nodes with exact visual rects
    const fontWeight = cs.fontWeight || '400'
    const fontSize = cs.fontSize || '12px'
    const fontFamily = cs.fontFamily || 'sans-serif'
    ctx.font = `${fontWeight} ${fontSize} ${fontFamily}`
    ctx.fillStyle = cs.color || '#0F172A'
    ctx.textBaseline = 'middle'

    for (const child of Array.from(node.childNodes)) {
      if (child.nodeType === Node.TEXT_NODE) {
        const txt = (child.textContent || '').replace(/\s+/g, ' ').trim()
        if (!txt) continue
        const range = document.createRange()
        range.selectNodeContents(child)
        const tr = range.getBoundingClientRect()
        if (tr.width > 0 && tr.height > 0) {
          ctx.fillText(txt, tr.left - rootRect.left, tr.top - rootRect.top + tr.height / 2, Math.max(tr.width + 8, w))
        }
      }
    }

    ctx.restore()

    for (const childEl of Array.from(node.children)) {
      walk(childEl)
    }
  }

  walk(el)
  return canvasToPngBlob(canvas)
}

export async function captureElementToPngBlob(
  el: HTMLElement,
  backgroundColor: string,
  fallbackDataUrl?: string | null,
): Promise<Blob> {
  const rect = el.getBoundingClientRect()
  const width = Math.max(120, Math.ceil(rect.width))
  const height = Math.max(80, Math.ceil(rect.height))
  const scale = 2

  // Tier 1: SVG foreignObject via data: URI (full fidelity HTML + SVG + Canvas)
  try {
    return await renderViaSvgDataUri(el, width, height, scale, backgroundColor)
  } catch {
    // Fall through to untainted fallbacks
  }

  // Tier 2: ECharts direct PNG composite (for chart widgets)
  if (fallbackDataUrl) {
    try {
      return await renderChartCardFallback(el, width, height, scale, backgroundColor, fallbackDataUrl)
    } catch {
      return dataUrlToBlob(fallbackDataUrl)
    }
  }

  // Tier 3: Pure Canvas 2D DOM-walker fallback (never taints canvas in any browser)
  return renderDirectCanvasFallback(el, width, height, scale, backgroundColor)
}

export function downloadPngBlob(blob: Blob, filename: string) {
  const safeName = filename.endsWith('.png') ? filename : `${filename}.png`
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = safeName
  document.body.appendChild(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 5000)
}

export async function copyPngBlobToClipboard(blobOrPromise: Blob | Promise<Blob>): Promise<void> {
  if (!navigator.clipboard || typeof ClipboardItem === 'undefined') {
    throw new Error('当前浏览器环境不支持图片剪贴板 API（请使用 HTTPS 或 localhost 访问，或改为保存 PNG 文件）')
  }
  if (blobOrPromise instanceof Promise) {
    try {
      await navigator.clipboard.write([new ClipboardItem({ 'image/png': blobOrPromise })])
      return
    } catch (firstErr) {
      // Fallback for browsers that only accept resolved Blob inside ClipboardItem
      const resolved = await blobOrPromise
      try {
        await navigator.clipboard.write([new ClipboardItem({ 'image/png': resolved })])
        return
      } catch {
        throw firstErr
      }
    }
  }
  await navigator.clipboard.write([new ClipboardItem({ 'image/png': blobOrPromise })])
}
