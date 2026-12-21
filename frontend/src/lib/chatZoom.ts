// The PDF's zoom following the chat: shrinking to fit beside it when it opens and
// growing back when it closes. A setting, so it can be turned off for the PDF to keep
// one size that already leaves room for the chat.

const KEY = 'leqtern.zoomFollowsChat'

/** Whether the zoom follows the chat in this browser. On unless turned off. */
export function savedZoomFollowsChat(): boolean {
  try {
    return localStorage.getItem(KEY) !== 'false'
  } catch {
    return true
  }
}

export function saveZoomFollowsChat(on: boolean) {
  try {
    localStorage.setItem(KEY, String(on))
  } catch {
    // Storage can be unavailable (private windows); the choice just isn't remembered.
  }
}

/** How much bigger than fitting beside the chat a PDF opens while the chat is closed. */
export const ROOM_FOR_CHAT = 1.15

/**
 * The zoom a PDF opens at with the chat closed: a little bigger than fits beside the chat,
 * but never wider than the viewer. In whole percents, like PDF.js's own zoom steps.
 */
export function openingScale(fitViewer: number, fitBesideChat: number) {
  // The small nudge keeps 1.15 from flooring to 1.14 through float error.
  return Math.floor(Math.min(fitViewer, fitBesideChat * ROOM_FOR_CHAT) * 100 + 1e-6) / 100
}

/** How far the viewer has gone from one width to another, from 0 to 1. */
export function progress(from: number, to: number, now: number) {
  if (from === to) return 1
  return Math.min(1, Math.max(0, (now - from) / (to - from)))
}

/**
 * How far right to move the pages so they stay where they were with the chat closed. The
 * chat takes `chatWidth` on the right, which moves the viewer's centre left by half that; the
 * pages follow it back only as far as they still fit beside the open chat (`openWidth` wide),
 * keeping `margin` from the viewer's right edge. While the chat slides, the shift grows with
 * it, so a page that must move moves along with the chat from the start, as far as it will
 * have to in the end, rather than waiting for the chat to reach it.
 */
export function centreShift(viewerWidth: number, chatWidth: number, openWidth: number, pageWidth: number, margin: number) {
  if (chatWidth <= 0 || openWidth <= 0) return 0
  const along = Math.min(1, chatWidth / openWidth)
  // The viewer's width once the chat is fully open.
  const openViewer = viewerWidth + chatWidth - Math.max(openWidth, chatWidth)
  const slack = (openViewer - pageWidth - margin) / 2
  return along * Math.max(0, Math.min(Math.max(openWidth, chatWidth) / 2, slack))
}
