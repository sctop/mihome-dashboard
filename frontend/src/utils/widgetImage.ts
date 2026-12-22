/**
 * Universal 2x Retina PNG export & clipboard copy utility for ALL dashboard widgets
 * (both ECharts canvas charts and pure HTML/SVG cards such as KPI, Tariff, Health, and Quick Grid).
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

function inlineCloneStyles(source: Element, clone: Element) {
  if (clone instanceof HTMLElement && clone.dataset.noCapture === 'true') {
    clone.remove()
    return
  }

  // Replace live <canvas> (e.g., ECharts) with a crisp raster <img> snapshot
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
      // Ignore tainted canvas
    }
    return
  }

  const cs = window.getComputedStyle(source)
  if (clone instanceof HTMLElement || clone instanceof SVGElement) {
    for (const prop of INLINE_STYLE_PROPS) {
      const val = cs.getPropertyValue(prop)
      if (val && val !== 'none' && val !== 'auto' && val !== 'normal') {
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

export async function captureElementToPngBlob(
  el: HTMLElement,
  backgroundColor: string,
  fallbackDataUrl?: string | null,
): Promise<Blob> {
  const rect = el.getBoundingClientRect()
  const width = Math.max(120, Math.ceil(rect.width))
  const height = Math.max(80, Math.ceil(rect.height))
  const scale = 2

  try {
    const clone = el.cloneNode(true) as HTMLElement
    inlineCloneStyles(el, clone)
    clone.style.width = `${width}px`
    clone.style.height = `${height}px`
    clone.style.margin = '0'
    clone.style.boxSizing = 'border-box'
    clone.setAttribute('xmlns', 'http://www.w3.org/1999/xhtml')

    const serialized = new XMLSerializer().serializeToString(clone)
    const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}" viewBox="0 0 ${width} ${height}"><foreignObject width="100%" height="100%">${serialized}</foreignObject></svg>`
    const svgBlob = new Blob([svg], { type: 'image/svg+xml;charset=utf-8' })
    const svgUrl = URL.createObjectURL(svgBlob)

    try {
      const img = await new Promise<HTMLImageElement>((resolve, reject) => {
        const i = new Image()
        i.onload = () => resolve(i)
        i.onerror = (err) => reject(err)
        i.src = svgUrl
      })

      const canvas = document.createElement('canvas')
      canvas.width = width * scale
      canvas.height = height * scale
      const ctx = canvas.getContext('2d')
      if (!ctx) throw new Error('无法创建画布上下文')
      ctx.fillStyle = backgroundColor
      ctx.fillRect(0, 0, canvas.width, canvas.height)
      ctx.scale(scale, scale)
      ctx.drawImage(img, 0, 0, width, height)

      const blob = await new Promise<Blob | null>((resolve) =>
        canvas.toBlob((b) => resolve(b), 'image/png'),
      )
      if (!blob) throw new Error('生成 PNG 失败')
      return blob
    } finally {
      URL.revokeObjectURL(svgUrl)
    }
  } catch (err) {
    if (fallbackDataUrl) {
      return dataUrlToBlob(fallbackDataUrl)
    }
    throw err
  }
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

export async function copyPngBlobToClipboard(blob: Blob): Promise<void> {
  if (!navigator.clipboard || typeof ClipboardItem === 'undefined') {
    throw new Error('当前浏览器环境不支持图片剪贴板 API（请使用 HTTPS 或 localhost 访问，或改为保存 PNG 文件）')
  }
  await navigator.clipboard.write([new ClipboardItem({ 'image/png': blob })])
}
