/** An image the reader pasted (or dropped) into the chat box, sent with their next question. */
export type PastedImage = {
  id: string
  /** What the model sees: a JPEG or PNG, base64, without the data URL prefix. Not saved. */
  data?: string
  mediaType: 'image/jpeg' | 'image/png'
  /** A small image shown on the chip and in the chat, as a data URL. Saved with the chat. */
  thumbnail: string
  /** Where the backend keeps the image, for showing it full size after a reload. */
  url?: string
}

/** The image at full size: from memory while there, else from the backend, else the thumbnail. */
export function fullImage(image: PastedImage): string {
  if (image.data) return `data:${image.mediaType};base64,${image.data}`
  return image.url ?? image.thumbnail
}

// The model scales anything with a longer side above about this down, so larger only costs upload.
const MAX_SIDE = 1568
const THUMBNAIL_SIDE = 240
/** The most images one question can carry. */
export const MAX_PASTED = 5

/** The image files in a paste or a drop, if any. */
export function imageFiles(data: DataTransfer | null): File[] {
  if (!data) return []
  return [...data.files].filter((f) => f.type.startsWith('image/'))
}

function loadImage(file: Blob): Promise<HTMLImageElement> {
  return new Promise((resolve, reject) => {
    const url = URL.createObjectURL(file)
    const image = new Image()
    image.onload = () => {
      URL.revokeObjectURL(url)
      resolve(image)
    }
    image.onerror = () => {
      URL.revokeObjectURL(url)
      reject(new Error('Not an image the browser can read'))
    }
    image.src = url
  })
}

function draw(image: HTMLImageElement, side: number, background?: string): HTMLCanvasElement {
  const scale = Math.min(1, side / Math.max(image.naturalWidth, image.naturalHeight))
  const canvas = document.createElement('canvas')
  canvas.width = Math.max(1, Math.round(image.naturalWidth * scale))
  canvas.height = Math.max(1, Math.round(image.naturalHeight * scale))
  const ctx = canvas.getContext('2d')!
  if (background) {
    ctx.fillStyle = background
    ctx.fillRect(0, 0, canvas.width, canvas.height)
  }
  ctx.drawImage(image, 0, 0, canvas.width, canvas.height)
  return canvas
}

/**
 * Read a pasted image file, scaled down to what the model can use. Screenshots stay PNG
 * (sharp text) unless JPEG is much smaller; transparent areas turn white in a JPEG.
 */
export async function readPastedImage(
  file: Blob,
  id: string,
  keep: (data: Blob) => Promise<string> = keepImage,
): Promise<PastedImage> {
  const image = await loadImage(file)
  const png = draw(image, MAX_SIDE).toDataURL('image/png')
  const jpeg = draw(image, MAX_SIDE, '#fff').toDataURL('image/jpeg', 0.9)
  const usePng = png.length < jpeg.length * 2
  const encoded = usePng ? png : jpeg
  // Kept on the backend so the chat can show it again after a reload; without it, only this session can.
  const url = await keep(await (await fetch(encoded)).blob()).catch(() => undefined)
  return {
    id,
    data: encoded.split(',')[1],
    mediaType: usePng ? 'image/png' : 'image/jpeg',
    thumbnail: draw(image, THUMBNAIL_SIDE, '#fff').toDataURL('image/jpeg', 0.8),
    ...(url && { url }),
  }
}

/** Have the backend keep an image; returns where to load it from. */
export async function keepImage(data: Blob): Promise<string> {
  const res = await fetch('/api/images', { method: 'POST', headers: { 'Content-Type': data.type }, body: data })
  if (!res.ok) throw new Error(`Could not keep the image (${res.status})`)
  const { id } = (await res.json()) as { id: string }
  return `/api/images/${encodeURIComponent(id)}`
}
