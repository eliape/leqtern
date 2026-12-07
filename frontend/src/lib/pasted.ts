/** An image the reader pasted (or dropped) into the chat box, sent with their next question. */
export type PastedImage = {
  id: string
  /** What the model sees: a JPEG or PNG, base64, without the data URL prefix. Not saved. */
  data?: string
  mediaType: 'image/jpeg' | 'image/png'
  /** A small image shown on the chip and in the chat, as a data URL. Saved with the chat. */
  thumbnail: string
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
export async function readPastedImage(file: Blob, id: string): Promise<PastedImage> {
  const image = await loadImage(file)
  const png = draw(image, MAX_SIDE).toDataURL('image/png')
  const jpeg = draw(image, MAX_SIDE, '#fff').toDataURL('image/jpeg', 0.9)
  const usePng = png.length < jpeg.length * 2
  const url = usePng ? png : jpeg
  return {
    id,
    data: url.split(',')[1],
    mediaType: usePng ? 'image/png' : 'image/jpeg',
    thumbnail: draw(image, THUMBNAIL_SIDE, '#fff').toDataURL('image/jpeg', 0.8),
  }
}
